"""Sends the game to a browser over WebRTC. The PS5's own H.264 is passed on untouched,
so the Pi does not re-encode; Hebrew subtitles travel separately and the page draws them."""
import re
import secrets
import threading
import time

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstWebRTC", "1.0")
gi.require_version("GstSdp", "1.0")
from gi.repository import Gst, GstSdp, GstWebRTC  # noqa: E402

KEY = re.compile(rb"\x00\x00\x01[\x05\x25\x45\x65]")
PICTURE = re.compile(rb"\x00\x00\x01[\x01\x21\x41\x61\x05\x25\x45\x65]")
SPS = re.compile(rb"\x00\x00\x01[\x07\x27\x47\x67]")
PROFILE = re.compile(r"profile-level-id=([0-9a-fA-F]{6})")
SAFE_PROFILE = "42e01f"  # the one every browser agrees to; they decode the others as well
MAX_VIEWERS = 3
Gst.init(None)


def is_key(frame):
    return KEY.search(frame[:1500]) is not None


def headers_of(frame):
    """SPS/PPS at the start of a frame, or b'' when it carries none."""
    m = PICTURE.search(frame[:1500])
    head = frame[:m.start()] if m else b""
    # The start code may be the 4-byte form; its extra zero belongs to the picture.
    return head.rstrip(b"\0") if SPS.search(head) else b""


class Viewer:
    def __init__(self, ask_key):
        self.id = secrets.token_urlsafe(12)
        self.ask_key = ask_key
        self.created = time.monotonic()
        self.dead = False
        self.connected = False
        self.primed = False    # first key frame went in, so the offer can be made
        self.synced = False    # a key frame was sent after the browser connected
        self.offer_ready = threading.Event()
        self.offer_error = None
        self.profile = SAFE_PROFILE
        self.pipe = Gst.parse_launch(
            "webrtcbin name=w bundle-policy=max-bundle latency=0 "
            "appsrc name=v is-live=true do-timestamp=true format=time max-bytes=0 "
            "caps=video/x-h264,stream-format=byte-stream,alignment=au "
            "! h264parse ! rtph264pay config-interval=-1 aggregate-mode=zero-latency pt=96 "
            "! application/x-rtp,media=video,encoding-name=H264,payload=96 ! w. "
            "appsrc name=a is-live=true do-timestamp=true format=time max-bytes=0 "
            "caps=audio/x-raw,format=S16LE,rate=48000,channels=2,layout=interleaved "
            "! audioconvert ! audioresample ! opusenc frame-size=10 bitrate=128000 "
            "audio-type=restricted-lowdelay ! rtpopuspay pt=97 "
            "! application/x-rtp,media=audio,encoding-name=OPUS,payload=97 ! w.")
        self.rtc = self.pipe.get_by_name("w")
        self.v = self.pipe.get_by_name("v")
        self.a = self.pipe.get_by_name("a")
        for i in range(2):
            t = self.rtc.emit("get-transceiver", i)
            t.set_property("direction", GstWebRTC.WebRTCRTPTransceiverDirection.SENDONLY)
            t.set_property("do-nack", i == 0)  # video only: Chrome rejects it on sound
        self.rtc.connect("on-negotiation-needed", self._negotiate)
        self.rtc.connect("notify::ice-gathering-state", self._gathered)
        self.rtc.connect("notify::connection-state", self._state)
        self.v.get_static_pad("src").add_probe(Gst.PadProbeType.EVENT_UPSTREAM, self._upstream)
        self.pipe.set_state(Gst.State.PLAYING)
        self.a.emit("push-buffer", Gst.Buffer.new_wrapped(bytes(48000 // 100 * 4 * 4)))

    # ---- called from the stream loop ----
    def video(self, frame, key):
        if self.dead:
            return
        if not self.primed:
            if key:
                self.primed = True
                self.v.emit("push-buffer", Gst.Buffer.new_wrapped(frame))
        elif self.connected:
            if key:
                self.synced = True
            if self.synced:
                self.v.emit("push-buffer", Gst.Buffer.new_wrapped(frame))

    def audio(self, pcm):
        if self.connected and not self.dead:
            self.a.emit("push-buffer", Gst.Buffer.new_wrapped(pcm))

    def finished(self):
        m = self.pipe.get_bus().pop_filtered(Gst.MessageType.ERROR)
        if m:
            print("viewer error:", *m.parse_error(), flush=True)
            self.dead = True
        if not self.connected and time.monotonic() - self.created > 25:
            self.dead = True
        return self.dead

    def close(self):
        self.dead = True
        self.pipe.set_state(Gst.State.NULL)

    # ---- signalling, called from the web server ----
    def offer(self, timeout=10):
        if not self.offer_ready.wait(timeout) or self.offer_error:
            self.dead = True
            raise RuntimeError(self.offer_error or "no offer")
        sdp = self.rtc.get_property("local-description").sdp.as_text()
        m = PROFILE.search(sdp)
        if m:
            self.profile = m.group(1)
        return PROFILE.sub("profile-level-id=" + SAFE_PROFILE, sdp)

    def answer(self, sdp):
        sdp = PROFILE.sub("profile-level-id=" + self.profile, sdp)
        res, msg = GstSdp.SDPMessage.new_from_text(sdp)
        if res != GstSdp.SDPResult.OK:
            raise ValueError("bad answer")
        desc = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.ANSWER, msg)
        self.rtc.emit("set-remote-description", desc, Gst.Promise.new())

    # ---- webrtcbin callbacks ----
    def _negotiate(self, rtc):
        def created(promise, *_):
            reply = promise.get_reply()
            if promise.wait() != Gst.PromiseResult.REPLIED or not reply or not reply.has_field("offer"):
                self.offer_error = "create-offer failed"
                self.offer_ready.set()
                return
            rtc.emit("set-local-description", reply.get_value("offer"), Gst.Promise.new())
        rtc.emit("create-offer", None, Gst.Promise.new_with_change_func(created, None))

    def _gathered(self, rtc, _):
        if rtc.get_property("ice-gathering-state") == GstWebRTC.WebRTCICEGatheringState.COMPLETE:
            self.offer_ready.set()

    def _state(self, rtc, _):
        s = rtc.get_property("connection-state")
        S = GstWebRTC.WebRTCPeerConnectionState
        if s == S.CONNECTED:
            print("viewer connected", flush=True)
            self.connected = True
            self.ask_key()
        elif s in (S.DISCONNECTED, S.FAILED, S.CLOSED):
            self.dead = True

    def _upstream(self, _pad, info):
        s = info.get_event().get_structure()
        if s and s.get_name() == "GstForceKeyUnit":
            self.ask_key()
        return Gst.PadProbeReturn.OK


class Viewers:
    def __init__(self, ask_key):
        self._ask, self._asked = ask_key, 0.0
        self.lock = threading.Lock()
        self.all = []
        self.headers = b""     # the PS5 sends these once, at the start of a stream
        self.first = None      # opening key frame, enough to prepare a new viewer at once

    def ask_key(self):
        now = time.monotonic()
        if now - self._asked > 0.5:
            self._asked = now
            self._ask()

    def add(self):
        with self.lock:
            if len(self.all) >= MAX_VIEWERS:
                raise ValueError("יש כבר יותר מדי מסכים מחוברים.")
            v = Viewer(self.ask_key)
            if self.first:
                v.video(self.first, True)
            self.all.append(v)
        self._asked = 0.0
        self.ask_key()
        return v

    def get(self, vid):
        with self.lock:
            return next((v for v in self.all if v.id == vid and not v.dead), None)

    def _live(self):
        with self.lock:
            gone = [v for v in self.all if v.finished()]
            self.all = [v for v in self.all if v not in gone]
            live = list(self.all)
        for v in gone:
            v.close()
        return live

    def video(self, frame):
        key = is_key(frame)
        if key:
            found = headers_of(frame)
            if found:
                self.headers = found
            elif self.headers:
                frame = self.headers + b"\0" + frame if frame[:3] == b"\0\0\1" else self.headers + frame
            if self.first is None:
                print("first key frame:", len(frame), "bytes, headers", len(self.headers), flush=True)
            self.first = frame
        live = self._live()
        for v in live:
            v.video(frame, key)
        if any(v.connected and not v.synced for v in live):
            self.ask_key()  # keeps asking, twice a second, until one arrives

    def audio(self, pcm):
        with self.lock:
            live = list(self.all)
        for v in live:
            v.audio(pcm)

    def close(self):
        with self.lock:
            gone, self.all = self.all, []
            self.headers, self.first = b"", None
        for v in gone:
            v.close()
