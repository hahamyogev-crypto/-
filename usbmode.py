"""Choose the best mode a USB capture card offers."""
import re

GST = {"NV12": "video/x-raw,format=NV12", "YUYV": "video/x-raw,format=YUY2",
       "MJPG": "image/jpeg"}


def pick_mode(listing, pi4):
    modes, fmt, size = [], None, None
    for line in listing.splitlines():
        if m := re.search(r"\]: '(\w{4})'", line):
            fmt = m.group(1)
        elif m := re.search(r"Size: Discrete (\d+)x(\d+)", line):
            size = (int(m.group(1)), int(m.group(2)))
        elif (m := re.search(r"\((\d+)\.\d+ fps\)", line)) and fmt in GST and size:
            modes.append((fmt, *size, int(m.group(1))))
    # Only 16:9 modes the Pi can move in real time. YUYV and MJPG cost CPU,
    # so the Pi 4 takes those at 720p.
    def ok(m):
        f, w, h, fps = m
        limit = 720 if pi4 and f != "NV12" else 1080
        return w * 9 == h * 16 and h <= limit and fps <= 60
    rank = {"NV12": 2, "YUYV": 1, "MJPG": 0}
    good = [m for m in modes if ok(m)]
    if not good:
        return "image/jpeg,width=1280,height=720,framerate=30/1"
    f, w, h, fps = max(good, key=lambda m: (m[3] >= 50, m[2] >= 720, m[2], rank[m[0]], m[3]))
    return f"{GST[f]},width={w},height={h},framerate={fps}/1"
