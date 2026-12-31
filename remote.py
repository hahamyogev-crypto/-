"""Remote Play mode: status screen, setup, connection and the translated stream."""
import glob
import json
import os
import re
import socket
import subprocess
import threading
import time

import ps5
import video
import viewer
import web
from video import Gst, env

HEIGHT = 1080 if env("STREAM", "720") == "1080" else 720
WIDTH = HEIGHT * 16 // 9
REASONS = {4: "מישהו אחר כבר מחובר ל-PS5 ב-Remote Play", 3: "ה-PS5 סירב לחיבור",
           6: "גרסת ה-PS5 חדשה מדי לתוכנה הזו", 9: "ה-PS5 סירב לחיבור"}


def my_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # sends nothing, only picks the outgoing address
            return s.getsockname()[0]
        except OSError:
            return None


def pads():
    """How many game controllers are connected."""
    if env("FAKE_PADS"):
        return int(env("FAKE_PADS"))
    try:
        text = open("/proc/bus/input/devices").read()
    except OSError:
        return 0
    n = 0
    for block in text.split("\n\n"):
        name = re.search(r'N: Name="(.*)"', block)
        if name and not re.search(r"Touchpad|Motion|Headset", name.group(1)) \
                and (re.search(r"Handlers=.*\bjs\d", block)
                     or re.search(r"Wireless Controller|Gamepad|DualS", name.group(1))):
            n += 1
    return n


def has_screen():
    """Is a TV or monitor plugged into the Pi itself?"""
    if env("VIDEO_SINK"):
        return True
    for p in glob.glob("/sys/class/drm/card*-HDMI-A-*/status"):
        if open(p).read().strip() == "connected":
            return True
    return False


def free_screen():
    """Turn off the system's first-boot 'enter new username' dialog; it needs a
    keyboard and covers the TV. No login account is created."""
    for cmd in (["systemctl", "mask", "--now", "userconfig.service"],
                ["systemctl", "stop", "getty@tty1.service"], ["chvt", "7"]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if r.returncode:
                print("screen setup:", " ".join(cmd), r.stderr.strip()[:200], flush=True)
        except (OSError, subprocess.TimeoutExpired) as e:
            print("screen setup:", cmd[0], type(e).__name__, flush=True)


def decoder():
    if env("DECODER"):
        return env("DECODER")
    # Pi 4 has an H.264 decoder in hardware; Pi 5 does it on the CPU.
    for p in glob.glob("/sys/class/video4linux/video*/name"):
        if "bcm2835-codec-decode" in open(p).read():
            return "v4l2h264dec"
    return "avdec_h264 max-threads=2"


class Remote:
    def __init__(self):
        self.lock = threading.Lock()
        self.message = ""      # last problem, shown on TV and on the setup page
        self.phase = "idle"    # idle / connecting / streaming
        self.need_passcode = False
        self.start_request = threading.Event()
        self.stop_request = threading.Event()
        self.proc = None
        self.screen = None
        self.translate = None
        self.viewers = viewer.Viewers(lambda: self.tell("idr"))
        self.sub_changed = threading.Condition()
        self.sub_seq, self.sub_text = 0, ""

    # ---- used by the setup page ----
    def status(self):
        p = ps5.load()
        return {"account": bool(p.get("account")), "paired": bool(p.get("regist_key")),
                "name": p.get("name", ""), "pads": pads(), "phase": self.phase,
                "message": self.message, "passcode": self.need_passcode}

    def tell(self, line):
        proc = self.proc
        if proc:
            try:
                with self.lock:
                    proc.stdin.write((line + "\n").encode())
                    proc.stdin.flush()
            except (OSError, ValueError):
                pass

    def send_passcode(self, pin):
        self.tell(f"pin {pin}")
        self.need_passcode = False

    # ---- used by the watch page ----
    def watch(self):
        if self.phase != "streaming":
            text = "מתחבר ל-PS5..." if self.phase == "connecting" else "המשחק לא פועל. מתחילים בדף ההגדרות."
            raise ValueError(self.message or text)
        v = self.viewers.add()
        return {"id": v.id, "sdp": v.offer()}

    def set_subtitle(self, text):
        with self.sub_changed:
            self.sub_seq, self.sub_text = self.sub_seq + 1, text
            self.sub_changed.notify_all()

    def next_subtitle(self, seq):
        with self.sub_changed:
            self.sub_changed.wait_for(lambda: self.sub_seq != seq, 20)
            return {"seq": self.sub_seq, "text": self.sub_text}

    # ---- TV status screen ----
    def show(self, text):
        if not has_screen():
            self.hide()
            return
        if self.screen is None:
            pipe = Gst.parse_launch(
                "videotestsrc pattern=black is-live=true ! video/x-raw,width=1280,height=720,framerate=10/1 "
                "! textoverlay name=sub font-desc=\"DejaVu Sans Bold 22\" valignment=center halignment=center "
                f"line-alignment=center ! {video.sink('screen')}")
            pipe.set_state(Gst.State.PLAYING)
            self.screen = pipe
        self.screen.get_by_name("sub").set_property("text", text)
        err = video.pop_error(self.screen)
        if err:
            print("screen error:", err, flush=True)
            self.hide()

    def hide(self):
        if self.screen:
            self.screen.set_state(Gst.State.NULL)
            self.screen = None

    def idle_text(self, pairing):
        ip = my_ip()
        if not ip:
            return "אין חיבור לרשת\nיש לחבר כבל רשת, או למלא WIFI_NAME ו-WIFI_PASSWORD\nבקובץ gta-he.conf שבכרטיס"
        page = f"http://{ip}"
        if pairing.get("regist_key"):
            page += "\nצפייה במסך אחר: " + page + "/watch"
        if not pairing.get("regist_key"):
            text = f"להגדרה ראשונה, פתחו בטלפון:\n{page}"
        elif not pads():
            text = f"לחצו על כפתור PS בשלט כדי להתחיל\n\nהגדרות: {page}"
        else:
            text = f"לא מחובר ל-PS5\nהפעלה והגדרות: {page}"
        return text + (f"\n\n{self.message}" if self.message else "")

    # ---- main loop ----
    def run(self):
        web.serve(self)
        if not env("VIDEO_SINK") and not env("FAKE_PADS"):
            free_screen()
            print("screen attached:", has_screen(), flush=True)
        threading.Thread(target=self.load_translator, daemon=True).start()
        last_pads, last_state = 0, "standby"
        while True:
            pairing = ps5.load()
            self.phase = "idle"
            self.show(self.idle_text(pairing))
            if not pairing.get("regist_key"):
                self.start_request.clear()
                time.sleep(1)
                continue
            console = ps5.find_paired(pairing, 1.0)
            state = console["state"] if console else "offline"
            n = pads()
            asked = self.start_request.is_set()
            pad_joined = n > last_pads
            turned_on = state == "ready" and last_state != "ready" and n > 0
            last_pads, last_state = n, state
            if asked or pad_joined or turned_on:
                self.start_request.clear()
                self.stop_request.clear()
                self.message = ""
                self.connect(pairing)
                # Wait for a fresh reason to connect, so leaving Remote Play stays left.
                last_pads, last_state = pads(), "ready"
            time.sleep(0.5)

    def load_translator(self):
        self.translate = video.Translator()

    def wait_ready(self, pairing):
        end, woke = time.monotonic() + 60, 0
        while time.monotonic() < end and not self.stop_request.is_set():
            c = ps5.find_paired(pairing, 1.0)
            if c and c["state"] == "ready":
                return c
            ip = c["ip"] if c else pairing["ip"]
            if time.monotonic() - woke > 5:
                woke = time.monotonic()
                try:
                    ps5.wake(ip, pairing["regist_key"])
                except OSError:
                    pass
        return None

    def connect(self, pairing):
        self.phase = "connecting"
        self.show("מתחבר ל-PS5...")
        for attempt in range(3):
            console = self.wait_ready(pairing)
            if self.stop_request.is_set():
                return
            if not console:
                self.message = "ה-PS5 לא נמצא ברשת. בדקו שהוא במצב מנוחה או דלוק."
                return
            if console["ip"] != pairing["ip"]:
                pairing["ip"] = console["ip"]
                ps5.save(pairing)
            again = self.session(pairing)
            self.phase = "connecting"
            if not again or self.stop_request.is_set():
                return
            self.show("החיבור נותק, מנסה שוב...")
            time.sleep(3)

    def session(self, pairing):
        """One stream. True when it is worth trying again."""
        e = dict(os.environ)
        screen = has_screen()
        e["LOCAL_AUDIO"] = "1" if screen else "0"
        e.setdefault("AUDIODEV", env("AUDIO_OUT") or "default:CARD=vc4hdmi0")
        self.proc = proc = subprocess.Popen(ps5.HELPER + ["stream"], stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, env=e)
        proc.stdin.write(f"{pairing['ip']} {pairing['regist_key']} {pairing['rp_key']} "
                         f"{pairing['account']} {HEIGHT}\n".encode())
        proc.stdin.flush()
        threading.Thread(target=self.watch_stop, args=(proc,), daemon=True).start()
        pipe = src = stop_ocr = None
        retry = True
        try:
            while True:
                kind, data = ps5.read_packet(proc.stdout)
                if kind is None:
                    break
                if kind == "sound":
                    self.viewers.audio(data)
                    continue
                if kind == "event":
                    print("ps5:", json.dumps(data), flush=True)
                    if data["event"] == "passcode":
                        self.need_passcode = True
                        self.message = "ה-PS5 מבקש את קוד הגישה של המשתמש. הזינו אותו בדף ההגדרות."
                        if pipe is None:
                            self.show(self.message + f"\nhttp://{my_ip()}")
                    elif data["event"] == "quit":
                        retry = data["error"] and data["code"] not in REASONS
                        if data["error"]:
                            self.message = REASONS.get(data["code"], "החיבור נכשל: " + data["reason"])
                    continue
                if pipe is None:
                    self.hide()
                    pipe, src, stop_ocr = self.play(screen)
                    self.phase, self.message, self.need_passcode = "streaming", "", False
                src.emit("push-buffer", Gst.Buffer.new_wrapped(data))
                self.viewers.video(data)
                err = video.pop_error(pipe)
                if err:
                    print("video error:", err, flush=True)
                    self.message = "תקלה בהצגת הווידאו"
                    break
        finally:
            self.proc = None
            self.need_passcode = False
            if stop_ocr:
                stop_ocr.set()
            self.viewers.close()
            self.set_subtitle("")
            if pipe:
                pipe.set_state(Gst.State.NULL)
            try:
                proc.stdin.close()  # also tells the helper to leave the session
                proc.stdout.close()
            except OSError:
                pass
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        return retry

    def watch_stop(self, proc):
        while proc.poll() is None:
            if self.stop_request.wait(0.3):
                self.tell("stop")
                return

    def play(self, screen):
        head = ("appsrc name=in is-live=true do-timestamp=true format=time max-bytes=0 "
                "caps=video/x-h264,stream-format=byte-stream,alignment=au "
                f"! h264parse ! {decoder()}")
        if screen and env("PASSTHROUGH", "0") == "1":
            pipe, stop = Gst.parse_launch(f"{head} ! {video.LIVE} ! {video.sink()}"), None
        else:
            build = video.overlay_text if screen else video.ocr_only
            pipe = Gst.parse_launch(build(head, WIDTH, HEIGHT))
            while self.translate is None:  # only right after power-on
                time.sleep(0.1)
            stop = video.start_ocr(pipe, HEIGHT, self.translate, self.set_subtitle)
        pipe.set_state(Gst.State.PLAYING)
        return pipe, pipe.get_by_name("in"), stop
