"""Setup page for the phone. Served to the home network only."""
import ipaddress
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ps5

PORT = int(os.environ.get("WEB_PORT", "80"))
PAIR_LOCK = threading.Lock()
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "watch.html"), encoding="utf-8") as _f:
    WATCH = _f.read()

PAGE = """<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>כתוביות בעברית ל-PS5</title>
<style>
:root{color-scheme:light dark}body{font:17px/1.5 system-ui,sans-serif;max-width:34rem;margin:auto;padding:1rem}
section{border-top:1px solid #8886;padding:.8rem 0}h1{font-size:1.4rem}h2{font-size:1.1rem;margin:.2rem 0}
input,button,select{font:inherit;padding:.6rem;border-radius:.5rem;border:1px solid #8888;width:100%;box-sizing:border-box;margin:.25rem 0}
button{background:#1559c7;color:#fff;border:0;font-weight:600}button:disabled{opacity:.5}button.alt{background:#666}
.ok::after{content:" \\2713";color:#1a8f4a}#msg{min-height:1.5em;font-weight:600}[hidden]{display:none}ol{padding-inline-start:1.3rem}
</style>
<h1>כתוביות בעברית ל-PS5</h1><p id="msg" role="status"></p>
<section><h2 id="h1">1. חשבון PlayStation</h2>
<ol><li><a href="LOGIN" target="_blank" rel="noreferrer">מתחברים באתר של Sony</a>. הסיסמה מוזנת רק אצלם.</li>
<li>בסוף מופיע דף כמעט ריק עם המילה redirect. מעתיקים את כל הכתובת שלו.</li><li>מדביקים כאן:</li></ol>
<input id="url" dir="ltr" autocomplete="off" aria-label="הכתובת מהדף של Sony" placeholder="https://remoteplay...">
<button onclick="go('account',{url:url.value})">שמירה</button></section>
<section><h2 id="h2">2. קישור ל-PS5</h2>
<p>ב-PS5: הגדרות &larr; מערכת &larr; Remote Play. מפעילים, ובוחרים "קישור מכשיר". מופיע קוד בן 8 ספרות.</p>
<button class="alt" onclick="find()">חיפוש PS5 ברשת</button><select id="con" aria-label="קונסולה" hidden></select>
<input id="pin" inputmode="numeric" maxlength="9" aria-label="קוד מה-PS5" placeholder="קוד בן 8 ספרות">
<button onclick="go('register',{ip:con.value,pin:pin.value})">קישור</button></section>
<section><h2 id="h3">3. שלט</h2><p>לוחצים יחד על PS ועל Create (Share) עד שהאור מהבהב מהר, ואז:</p>
<button onclick="go('controller',{})">חיבור השלט</button><p>אפשר גם פשוט לחבר את השלט ל-Pi בכבל USB.</p></section>
<section id="pc" hidden><h2>קוד הגישה של המשתמש ב-PS5</h2><input id="code" inputmode="numeric" maxlength="4" aria-label="קוד גישה">
<button onclick="go('passcode',{pin:code.value})">שליחה</button></section>
<section><h2>4. משחקים</h2><button onclick="go('start',{})">התחלה</button>
<p>המשחק עם הכתוביות מוצג בכתובת הזו. אפשר לפתוח אותה בדפדפן של הטלוויזיה, המחשב או הטלפון:<br><a id="w" href="/watch" dir="ltr"></a></p><button class="alt" onclick="go('stop',{})">עצירה</button></section>
<section><h2>תחזוקה</h2><button class="alt" onclick="go('update',{})">עדכון התוכנה</button><p><a href="/log">יומן לאיתור תקלות</a></p></section>
<script>
const $=i=>document.getElementById(i);let busy=false;
async function api(p,b){const r=await fetch('/api/'+p,{method:'POST',headers:{'Content-Type':'application/json','X-Setup':'1'},body:JSON.stringify(b||{})});return r.json()}
async function go(p,b){busy=true;document.querySelectorAll('button').forEach(x=>x.disabled=true);$('msg').textContent='רגע...';
 try{const r=await api(p,b);$('msg').textContent=r.error||r.ok||''}catch(e){$('msg').textContent='אין תשובה מה-Pi'}
 document.querySelectorAll('button').forEach(x=>x.disabled=false);setTimeout(()=>busy=false,6000);tick(true)}
async function find(){busy=true;$('msg').textContent='מחפש...';const r=await api('find');const c=$('con');c.replaceChildren(...r.consoles.map(x=>new Option(x.name+' ('+x.ip+')',x.ip)));
 c.hidden=!r.consoles.length;$('msg').textContent=r.consoles.length?'נמצא':'לא נמצא PS5. בדקו שהוא דלוק ובאותה רשת.';setTimeout(()=>busy=false,4000)}
async function tick(q){try{const s=await api('status');$('h1').className=s.account?'ok':'';$('h2').className=s.paired?'ok':'';$('h3').className=s.pads?'ok':'';
 $('pc').hidden=!s.passcode;if(!busy&&!q)$('msg').textContent=s.message||({connecting:'מתחבר...',streaming:'משחקים!'})[s.phase]||''}catch(e){}}
$('w').textContent=location.origin+'/watch';setInterval(tick,3000);tick();
</script></html>""".replace("LOGIN", ps5.LOGIN_URL.replace("&", "&amp;"))


def pair_controller(seconds=30):
    """Pair a PlayStation controller that is in pairing mode, with bluetoothctl."""
    subprocess.run(["rfkill", "unblock", "bluetooth"], check=False)

    def ctl(*a, timeout=20):
        try:
            return subprocess.run(["bluetoothctl", *a], capture_output=True, text=True,
                                  timeout=timeout).stdout
        except subprocess.TimeoutExpired:
            return ""
    ctl("power", "on")
    scan = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
    try:
        scan.stdin.write("agent NoInputNoOutput\ndefault-agent\npairable on\nscan on\n")
        scan.stdin.flush()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(1.5)
            for mac, name in re.findall(r"Device ([0-9A-F:]{17}) (.+)", ctl("devices")):
                if not re.search(r"Wireless Controller|DualS", name):
                    continue
                info = ctl("info", mac)
                if "Connected: yes" in info and "Paired: yes" in info:
                    return True
                if "RSSI" not in info:
                    continue  # remembered, but not in pairing mode now
                if "Paired: yes" in info:
                    ctl("remove", mac)  # it was paired elsewhere since; start clean
                    continue
                ctl("pair", mac)
                ctl("trust", mac)
                ctl("connect", mac)
                if "Connected: yes" in ctl("info", mac):
                    return True
        return False
    finally:
        try:
            scan.stdin.write("scan off\nquit\n")
            scan.stdin.close()
            scan.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            scan.kill()


RAW = "https://raw.githubusercontent.com/hahamyogev-crypto/-/main/"
FIX = "/boot/firmware/fix"
FILES = ["fix/sitecustomize.py", "viewer.py", "web.py", "remote.py", "video.py", "ps5.py",
         "textproc.py", "usbmode.py", "watch.html"]


def update():
    """Fetch the current program files from the project page and restart."""
    new = {}
    for name in FILES:
        with urllib.request.urlopen(RAW + name, timeout=20) as r:
            data = r.read()
        if name.endswith(".py"):
            compile(data, name, "exec")
        new[os.path.basename(name)] = data
    os.makedirs(FIX, exist_ok=True)
    for name, data in new.items():
        with open(os.path.join(FIX, name + ".new"), "wb") as f:
            f.write(data)
    for name in new:
        os.replace(os.path.join(FIX, name + ".new"), os.path.join(FIX, name))
    os.sync()
    threading.Timer(1, subprocess.run, [["systemctl", "--no-block", "restart", "gta-he"]]).start()


def handle(remote, action, body):
    if action == "update":
        update()
        return {"ok": "עודכן. התוכנה עולה מחדש, חכו כחצי דקה."}
    if action == "status":
        return remote.status()
    if action == "find":
        return {"consoles": [{"ip": c["ip"], "name": c["name"]} for c in ps5.discover(2.5)]}
    if action == "account":
        text = str(body.get("url", "")).strip()
        account = text if ps5.valid_account(text) else ps5.account_from_redirect(text)
        old = ps5.load()
        ps5.save(old if old.get("account") == account else {"account": account})
        return {"ok": "החשבון נשמר. עוברים לשלב 2."}
    if action == "register":
        data = ps5.load()
        if not data.get("account"):
            raise ValueError("קודם צריך להשלים את שלב 1.")
        pin = re.sub(r"\D", "", str(body.get("pin", "")))
        if len(pin) != 8:
            raise ValueError("הקוד צריך להיות בן 8 ספרות.")
        found = ps5.discover(2.5)
        ip = body.get("ip")
        console = next((c for c in found if c["ip"] == ip), None) or (found[0] if len(found) == 1 else None)
        if not console:
            raise ValueError("לא נמצא PS5. לחצו על חיפוש ובחרו קונסולה.")
        key, rp = ps5.register(console["ip"], data["account"], pin)
        data.update(regist_key=key, rp_key=rp, ip=console["ip"], id=console["id"], name=console["name"])
        ps5.save(data)
        return {"ok": "ה-PS5 מקושר. עוברים לשלב 3."}
    if action == "controller":
        if not PAIR_LOCK.acquire(blocking=False):
            raise ValueError("החיבור כבר בתהליך.")
        try:
            if pair_controller():
                return {"ok": "השלט מחובר."}
        finally:
            PAIR_LOCK.release()
        raise ValueError("השלט לא נמצא. ודאו שהאור שלו מהבהב מהר ונסו שוב.")
    if action == "passcode":
        pin = str(body.get("pin", ""))
        if not re.fullmatch(r"\d{4}", pin):
            raise ValueError("הקוד צריך להיות בן 4 ספרות.")
        remote.send_passcode(pin)
        return {"ok": "נשלח"}
    if action == "start":
        if not ps5.load().get("regist_key"):
            raise ValueError("קודם צריך להשלים את שלבים 1 ו-2.")
        remote.stop_request.clear()
        remote.start_request.set()
        return {"ok": "מתחיל..."}
    if action == "watch":
        return remote.watch()
    if action == "answer":
        v = remote.viewers.get(str(body.get("id", "")))
        if not v:
            raise ValueError("החיבור פג.")
        v.answer(str(body.get("sdp", "")))
        return {"ok": ""}
    if action == "subtitle":
        return remote.next_subtitle(body.get("seq"))
    if action == "stop":
        remote.start_request.clear()
        remote.stop_request.set()
        return {"ok": "נעצר"}
    return {"error": "פעולה לא מוכרת"}


def serve(remote):
    class Handler(BaseHTTPRequestHandler):
        timeout = 60

        def reply(self, code, kind, data):
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            # Home network only, and only when opened by address (stops DNS rebinding).
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            good = re.fullmatch(r"[\d.]+|localhost|[\w-]+\.local", host)
            return ipaddress.ip_address(self.client_address[0]).is_private and good

        def do_GET(self):
            if not self.allowed():
                return self.reply(403, "text/plain", b"")
            if self.path == "/watch":
                return self.reply(200, "text/html", WATCH.encode())
            if self.path == "/log":
                out = subprocess.run(["journalctl", "-b", "-u", "gta-he", "-n", "300", "--no-pager", "-o", "cat"],
                                     capture_output=True).stdout
                return self.reply(200, "text/plain", out)
            if self.path != "/":
                return self.reply(404, "text/plain", b"")
            self.reply(200, "text/html", PAGE.encode())

        def do_POST(self):
            # The custom header keeps other web sites from sending commands here.
            size = int(self.headers.get("Content-Length") or 0)
            if not self.allowed() or self.headers.get("X-Setup") != "1" or size > 60000:
                return self.reply(403, "text/plain", b"")
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
                out = handle(remote, self.path.removeprefix("/api/"), body)
            except ValueError as e:
                out = {"error": str(e)}
            except Exception as e:
                print("setup page error:", type(e).__name__, e, flush=True)
                out = {"error": "תקלה. נסו שוב."}
            self.reply(200, "application/json", json.dumps(out).encode())

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
