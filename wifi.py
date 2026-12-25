"""Moves Wi-Fi details from gta-he.conf into NetworkManager, then blanks the password."""
import re
import subprocess
import sys

path = sys.argv[1]
text = open(path, encoding="utf-8").read()


def get(key):
    m = re.search(rf"^{key}=(.*)$", text, re.M)
    return m.group(1).strip().strip("\"'") if m else ""


name, password, country = get("WIFI_NAME"), get("WIFI_PASSWORD"), get("WIFI_COUNTRY") or "IL"
if name and password:
    subprocess.run(["raspi-config", "nonint", "do_wifi_country", country], check=False)
    subprocess.run(["rfkill", "unblock", "wifi"], check=False)
    subprocess.run(["nmcli", "radio", "wifi", "on"], check=False)
    subprocess.run(["nmcli", "con", "delete", "gta-he"], check=False, capture_output=True)
    r = subprocess.run(["nmcli", "con", "add", "type", "wifi", "con-name", "gta-he", "ifname", "wlan0",
                        "ssid", name, "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password,
                        "802-11-wireless.powersave", "2", "connection.autoconnect", "yes"],
                       capture_output=True, text=True)
    if r.returncode == 0:
        subprocess.run(["nmcli", "con", "up", "gta-he"], check=False, timeout=60)
        text = re.sub(r"^WIFI_PASSWORD=.*$", "WIFI_PASSWORD=", text, flags=re.M)
        open(path, "w", encoding="utf-8").write(text)
        print("wifi saved")
    else:
        print("wifi settings were not accepted:", r.stderr.replace(password, "***"))
