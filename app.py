#!/usr/bin/env python3
"""PS5 (network or HDMI in) -> Hebrew subtitle overlay -> HDMI out."""
import glob
import os
import re
import subprocess
import sys

import video
from usbmode import pick_mode
from video import Gst, env

W, H = int(env("CAP_W", "1920")), int(env("CAP_H", "1080"))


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
    if passthrough:
        p = f"{src} ! {video.LIVE} ! {video.sink()}"
    else:
        p = video.overlay_text(src, W, H)
    if env("AUDIO_IN") and env("AUDIO_OUT"):
        p += (f" alsasrc device=\"{env('AUDIO_IN')}\" buffer-time=40000 ! queue ! audioconvert "
              f"! audioresample ! alsasink device=\"{env('AUDIO_OUT')}\" sync=false buffer-time=40000")
    return p


def main():
    if env("SOURCE", "remote") == "remote":
        import remote
        remote.Remote().run()
        return
    passthrough = env("PASSTHROUGH", "0") == "1"
    kind, dev = find_source()
    print("input:", kind, dev, flush=True)
    pipe = Gst.parse_launch(pipeline_text(kind, dev, passthrough))
    if not passthrough:
        video.start_ocr(pipe, H, video.Translator())
    pipe.set_state(Gst.State.PLAYING)
    print("video stopped:", video.pop_error(pipe, 10**12), flush=True)
    pipe.set_state(Gst.State.NULL)
    sys.exit(1)


if __name__ == "__main__":
    main()
