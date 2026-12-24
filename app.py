#!/usr/bin/env python3
"""HDMI in -> Hebrew subtitle overlay -> HDMI out."""
import glob
import os
import queue
import re
import subprocess
import sys
import threading
import time

import gi
import numpy as np

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

import textproc as tp  # noqa: E402
from usbmode import pick_mode  # noqa: E402

env = os.environ.get
W, H = int(env("CAP_W", "1920")), int(env("CAP_H", "1080"))
MODEL = "/opt/gta-he/model"


def is_pi4():
    try:
        return "Raspberry Pi 4" in open("/proc/device-tree/model").read()
    except OSError:
        return False


def find_source():
    want = env("SOURCE", "auto")
    csi = usb = None
    unicam = False
    for path in sorted(glob.glob("/sys/class/video4linux/video*")):
        name = open(path + "/name").read().strip()
        dev = "/dev/" + os.path.basename(path)
        driver = os.path.basename(os.path.realpath(path + "/device/driver"))
        if name == "rp1-cfe-csi2_ch0":
            csi = csi or dev
        elif name.startswith("unicam"):  # Pi 4: exists only when the bridge was found
            csi = csi or dev
            unicam = True
        elif driver == "uvcvideo":
            usb = usb or dev
    has_bridge = unicam or any("tc358743" in open(p).read()
                     for p in glob.glob("/sys/class/video4linux/v4l-subdev*/name"))
    if want != "usb" and csi and has_bridge:
        return "csi", csi
    if want != "csi" and usb:
        return "usb", usb
    sys.exit("No HDMI input found. Check the cable, the board and SOURCE in gta-he.conf")


class Translator:
    def __init__(self):
        import ctranslate2
        import sentencepiece
        self.sp = sentencepiece.SentencePieceProcessor(model_file=MODEL + "/sentencepiece.model")
        self.tr = ctranslate2.Translator(MODEL + "/model", device="cpu",
                                         compute_type="int8", intra_threads=2)
        self.cache = {}

    def __call__(self, text):
        if text not in self.cache:
            if len(self.cache) > 2000:
                self.cache.clear()
            parts = [p for p in re.split(r"(?<=[.!?])\s+", text) if p]
            res = self.tr.translate_batch([self.sp.encode(p, out_type=str) for p in parts],
                                          beam_size=2, max_decoding_length=120)
            self.cache[text] = " ".join(
                self.sp.decode(r.hypotheses[0]).replace("▁", " ").strip() for r in res)
        return self.cache[text]


def pipeline_text(kind, dev, passthrough):
    global W, H
    if kind == "csi":
        src = f"v4l2src device={dev} ! video/x-raw,format=RGB,width={W},height={H}"
        # The bridge delivers BGR byte order although V4L2 labels it RGB.
        if env("SWAP_RB", "1") == "1":
            src += " ! capssetter caps=video/x-raw,format=BGR"
    else:
        caps = env("USB_CAPS", "auto")
        if caps == "auto":
            listing = subprocess.run(["v4l2-ctl", "-d", dev, "--list-formats-ext"],
                                     capture_output=True, text=True).stdout
            caps = pick_mode(listing, is_pi4())
        W, H = (int(re.search(k + r"=(\d+)", caps).group(1)) for k in ("width", "height"))
        print("usb mode:", caps, flush=True)
        src = f"v4l2src device={dev} ! {caps}" + (" ! jpegdec" if "jpeg" in caps else "")
    live = "queue max-size-buffers=1 max-size-bytes=0 max-size-time=0 leaky=downstream"
    sink = "videoconvert n-threads=3 ! kmssink sync=false"
    if passthrough:
        p = f"{src} ! {live} ! {sink}"
    else:
        x0, y0, x1, y1 = (float(v) for v in env("CROP", "0.15,0.78,0.85,0.97").split(","))
        font = env("FONT", "DejaVu Sans Bold 26")
        p = (f"{src} ! tee name=t "
             f"t. ! {live} ! textoverlay name=sub font-desc=\"{font}\" valignment=bottom "
             f"halignment=center line-alignment=center shaded-background=true ypad=16 ! {sink} "
             f"t. ! {live} ! videorate drop-only=true ! video/x-raw,framerate=5/1 "
             f"! videocrop left={int(x0*W)} top={int(y0*H)} right={int((1-x1)*W)} "
             f"bottom={int((1-y1)*H)} ! videoconvert ! video/x-raw,format=GRAY8 "
             f"! appsink name=ocr emit-signals=true max-buffers=1 drop=true sync=false")
    if env("AUDIO_IN") and env("AUDIO_OUT"):
        p += (f" alsasrc device=\"{env('AUDIO_IN')}\" buffer-time=40000 ! queue ! audioconvert "
              f"! audioresample ! alsasink device=\"{env('AUDIO_OUT')}\" sync=false buffer-time=40000")
    return p


def worker(frames, overlay):
    translate = Translator()
    threshold = int(env("THRESHOLD", "200"))
    prev = done = None
    last, empty_since = "", None

    def show(text):
        GLib.idle_add(overlay.set_property, "text", text)

    while True:
        gray = frames.get()
        try:
            mask = tp.text_mask(gray, threshold)
            if not tp.has_text(mask):
                empty_since = empty_since or time.monotonic()
                if last and time.monotonic() - empty_since > 0.4:
                    show("")
                    last, done = "", None
                prev = mask
                continue
            empty_since = None
            stable = not tp.changed(prev, mask)
            prev = mask
            # Same line still on screen, or a line that is still fading in.
            if not tp.changed(done, mask) or (not stable and done is None):
                continue
            t0 = time.monotonic()
            text = tp.ocr(mask, 1.5 * 1080 / H)
            done = mask
            if not text:
                if last:
                    show("")
                    last = ""
                continue
            if tp.same(text, last):
                continue
            last = text
            hebrew = translate(text)
            show(hebrew)
            print(f"{int((time.monotonic()-t0)*1000)}ms | {text} | {hebrew}", flush=True)
        except Exception as e:  # one bad line must not stop the video
            print("subtitle error:", e, flush=True)


def main():
    Gst.init(None)
    passthrough = env("PASSTHROUGH", "0") == "1"
    kind, dev = find_source()
    print("input:", kind, dev, flush=True)
    pipe = Gst.parse_launch(pipeline_text(kind, dev, passthrough))
    loop = GLib.MainLoop()
    failed = []

    def on_message(_bus, m):
        if m.type == Gst.MessageType.ERROR:
            print("video error:", *m.parse_error(), flush=True)
            failed.append(1)
            loop.quit()
        elif m.type == Gst.MessageType.EOS:
            failed.append(1)
            loop.quit()

    bus = pipe.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_message)

    if not passthrough:
        frames = queue.Queue(maxsize=1)

        def on_sample(sink):
            s = sink.emit("pull-sample")
            c = s.get_caps().get_structure(0)
            w, h = c.get_value("width"), c.get_value("height")
            buf = s.get_buffer()
            data = buf.extract_dup(0, buf.get_size())
            stride = len(data) // h
            img = np.frombuffer(data, np.uint8)[:stride * h].reshape(h, stride)[:, :w]
            if not frames.full():
                frames.put_nowait(img)
            return Gst.FlowReturn.OK

        pipe.get_by_name("ocr").connect("new-sample", on_sample)
        threading.Thread(target=worker, args=(frames, pipe.get_by_name("sub")),
                         daemon=True).start()

    pipe.set_state(Gst.State.PLAYING)
    loop.run()
    pipe.set_state(Gst.State.NULL)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
