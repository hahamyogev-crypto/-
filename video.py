"""Shared video parts: GStreamer pipeline pieces, OCR branch and Hebrew overlay."""
import os
import queue
import re
import threading
import time

import gi
import numpy as np

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

import textproc as tp  # noqa: E402

env = os.environ.get
MODEL = env("MODEL_DIR", "/opt/gta-he/model")
LIVE = "queue max-size-buffers=1 max-size-bytes=0 max-size-time=0 leaky=downstream"
Gst.init(None)


def sink(kind="stream"):
    return env("VIDEO_SINK", "").replace("KIND", kind) or "videoconvert n-threads=3 ! kmssink sync=false"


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


def ocr_branch(w, h):
    x0, y0, x1, y1 = (float(v) for v in env("CROP", "0.15,0.78,0.85,0.97").split(","))
    even = lambda v: int(v) // 2 * 2  # noqa: E731  chroma needs even offsets
    return (f"videorate drop-only=true ! video/x-raw,framerate=5/1 "
            f"! videocrop left={even(x0*w)} top={even(y0*h)} right={even((1-x1)*w)} "
            f"bottom={even((1-y1)*h)} ! videoconvert ! video/x-raw,format=GRAY8 "
            f"! appsink name=ocr emit-signals=true max-buffers=1 drop=true sync=false")


def overlay_text(src, w, h):
    """src -> screen with an overlay named 'sub', plus a cropped 5 fps branch for OCR."""
    font = env("FONT", "DejaVu Sans Bold 20")
    return (f"{src} ! tee name=t "
            f"t. ! {LIVE} ! textoverlay name=sub font-desc=\"{font}\" valignment=bottom "
            f"halignment=center line-alignment=center shaded-background=true ypad=16 ! {sink()} "
            f"t. ! {LIVE} ! {ocr_branch(w, h)}")


def worker(frames, show, height, translate, stop):
    threshold = int(env("THRESHOLD", "200"))
    prev = done = None
    last, empty_since = "", None

    while not stop.is_set():
        try:
            gray = frames.get(timeout=0.5)
        except queue.Empty:
            continue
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
            text = tp.ocr(mask, 1.5 * 1080 / height)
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


def ocr_only(src, w, h):
    """Just the 5 fps OCR branch, for when no screen is attached to the Pi."""
    return f"{src} ! {LIVE} ! {ocr_branch(w, h)}"


def start_ocr(pipe, height, translate, on_text=None):
    """Connect the OCR branch to a worker thread. Returns an Event that stops it."""
    frames, stop = queue.Queue(maxsize=1), threading.Event()

    def on_sample(appsink):
        s = appsink.emit("pull-sample")
        c = s.get_caps().get_structure(0)
        w, h = c.get_value("width"), c.get_value("height")
        buf = s.get_buffer()
        data = buf.extract_dup(0, buf.get_size())
        stride = len(data) // h
        img = np.frombuffer(data, np.uint8)[:stride * h].reshape(h, stride)[:, :w]
        if not frames.full():
            frames.put_nowait(img)
        return Gst.FlowReturn.OK

    overlay = pipe.get_by_name("sub")

    def show(text):
        if overlay:
            overlay.set_property("text", text)
        if on_text:
            on_text(text)

    pipe.get_by_name("ocr").connect("new-sample", on_sample)
    threading.Thread(target=worker, daemon=True,
                     args=(frames, show, height, translate, stop)).start()
    return stop


def pop_error(pipe, timeout_ms=0):
    """Next error/end message as text, or None."""
    m = pipe.get_bus().timed_pop_filtered(timeout_ms * Gst.MSECOND,
                                          Gst.MessageType.ERROR | Gst.MessageType.EOS)
    if m is None:
        return None
    return "end of stream" if m.type == Gst.MessageType.EOS else " ".join(map(str, m.parse_error()))
