"""Talks to the PS5 on the local network: find, wake, register. Keeps the pairing file."""
import base64
import json
import os
import re
import socket
import struct
import subprocess
import time
import urllib.parse
import urllib.request

env = os.environ.get
HELPER = env("PS5STREAM", "/opt/gta-he/ps5stream").split()
STATE = env("STATE_FILE", "/var/lib/gta-he/ps5.json")
PORT = int(env("PS5_PORT", "9302"))
BROADCAST = env("PS5_BROADCAST", "255.255.255.255")
VERSION = "00030010"

# Same public client that chiaki-ng uses to read the account number. The password is
# typed only on Sony's own page; this device sees just the one-time code.
CLIENT = "ba495a24-818c-472b-b12d-ff231c1b5745"
SECRET = "mvaiZkRsAsI1IBkY"
REDIRECT = "https://remoteplay.dl.playstation.net/remoteplay/redirect"
AUTH = "https://auth.api.sonyentertainmentnetwork.com/2.0/oauth/"
LOGIN_URL = (AUTH + "authorize?service_entity=urn:service-entity:psn&response_type=code&client_id="
             + CLIENT + "&redirect_uri=" + REDIRECT + "&scope=psn:clientapp&request_locale=en_US"
             "&ui=pr&service_logo=ps&layout_type=popup&smcid=remoteplay&prompt=always"
             "&PlatformPrivacyWs1=minimal&")


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(data):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    fd = os.open(STATE + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(STATE + ".tmp", STATE)


def parse_reply(data):
    lines = data.decode("utf-8", "replace").replace("\r", "").split("\n")
    m = re.match(r"HTTP/1\.\d (\d+)", lines[0])
    if not m:
        return None
    h = dict(line.split(":", 1) for line in lines[1:] if ":" in line)
    return {"state": {"200": "ready", "620": "standby"}.get(m.group(1), "unknown"),
            "id": h.get("host-id", "").strip(), "name": h.get("host-name", "PS5").strip(),
            "type": h.get("host-type", "").strip()}


def discover(seconds=1.0, host=None):
    """List of consoles that answered, each {ip, id, name, state}."""
    found = {}
    msg = f"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:{VERSION}\n".encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.2)
        end = time.monotonic() + seconds
        next_send = 0
        while time.monotonic() < end:
            if time.monotonic() >= next_send:
                next_send = time.monotonic() + 0.5
                for target in {BROADCAST, host} - {None}:
                    try:
                        s.sendto(msg, (target, PORT))
                    except OSError:
                        pass  # no network yet
            try:
                data, addr = s.recvfrom(4096)
            except OSError:
                continue
            r = parse_reply(data)
            if r and r["type"] in ("PS5", ""):
                found[addr[0]] = dict(r, ip=addr[0])
    return list(found.values())


def find_paired(pairing, seconds=1.0):
    for c in discover(seconds, pairing.get("ip")):
        if c["id"] == pairing.get("id"):
            return c
    return None


def wake(ip, regist_key):
    msg = ("WAKEUP * HTTP/1.1\nclient-type:vr\nauth-type:R\nmodel:w\napp-type:r\n"
           f"user-credential:{int(regist_key, 16)}\n"
           f"device-discovery-protocol-version:{VERSION}\n").encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(msg, (ip, PORT))


def account_from_redirect(url):
    """The address of the page Sony shows after sign-in -> account id."""
    code = urllib.parse.parse_qs(urllib.parse.urlparse(url.strip()).query).get("code", [""])[0]
    if not re.fullmatch(r"[A-Za-z0-9._-]{4,200}", code):
        raise ValueError("הכתובת שהודבקה לא מכילה קוד. צריך להעתיק את כל הכתובת מהדף האחרון.")
    basic = "Basic " + base64.b64encode(f"{CLIENT}:{SECRET}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code,
                                   "redirect_uri": REDIRECT}).encode()
    try:
        def call(address, data=None):
            req = urllib.request.Request(address, data=data, headers={"Authorization": basic})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        token = call(AUTH + "token", body)["access_token"]
        user = call(AUTH + "token/" + urllib.parse.quote(token))["user_id"]
    except (OSError, KeyError, ValueError) as e:
        print("account lookup failed:", type(e).__name__, getattr(e, "code", ""), flush=True)
        raise ValueError("הקוד לא התקבל. הוא תקף לזמן קצר, אז יש להתחבר ולהעתיק שוב.") from None
    return base64.b64encode(int(user).to_bytes(8, "little")).decode()


def valid_account(text):
    try:
        return len(base64.b64decode(text, validate=True)) == 8
    except ValueError:
        return False


def read_packet(stream):
    head = stream.read(5)
    if len(head) < 5:
        return None, None
    size = struct.unpack("<I", head[1:])[0]
    data = stream.read(size)
    if len(data) < size:
        return None, None
    if head[:1] == b"J":
        return "event", json.loads(data)
    return ("sound" if head[:1] == b"A" else "video"), data


def register(ip, account, pin):
    p = subprocess.run(HELPER + ["register"], input=f"{ip} {account} {pin}\n".encode(),
                       stdout=subprocess.PIPE, timeout=40)
    import io
    kind, data = read_packet(io.BytesIO(p.stdout))
    if kind == "event" and data["event"] == "registered":
        return data["regist_key"], data["rp_key"]
    raise ValueError("ה-PS5 דחה את הקישור. צריך לפתוח קוד חדש ב-PS5 ולוודא שהחשבון נכון.")
