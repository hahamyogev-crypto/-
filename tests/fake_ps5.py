"""Pretends to be a PS5 for discovery (UDP) and to be the ps5stream helper (argv)."""
import json, os, re, socket, struct, subprocess, sys, time
def packet(t, b): sys.stdout.buffer.write(t + struct.pack("<I", len(b)) + b); sys.stdout.buffer.flush()
if sys.argv[1] == "discovery":
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 9302)); ready = False
    while True:
        d, a = s.recvfrom(2000)
        if d.startswith(b"WAKEUP"):
            assert b"user-credential:3735928559\n" in d; ready = True; print("woken", flush=True)
        else:
            s.sendto(f"HTTP/1.1 {'200 Ok' if ready else '620 Server Standby'}\nhost-id:AABB\nhost-type:PS5\nhost-name:Test PS5\nhost-request-port:997\n".encode(), a)
elif sys.argv[1] == "register":
    ip, acc, pin = sys.stdin.readline().split()
    packet(b"J", json.dumps({"event": "registered", "regist_key": "deadbeef", "rp_key": "00" * 16} if pin == "12345678" else {"event": "register_failed"}).encode())
elif sys.argv[1] == "stream":
    assert sys.stdin.readline().split()[1:] == ["deadbeef", "00" * 16, "AQIDBAUGBwg=", "720"]
    packet(b"J", b'{"event":"connected"}')
    data = open(os.environ["TEST_H264"], "rb").read()
    aud = b"\0\0\0\1\x09"
    import array, math
    tone = array.array("h", (int(6000 * math.sin(2 * math.pi * 440 * i / 48000)) for i in range(48000) for _ in "LR")).tobytes()
    t0, n = time.time(), 0
    def bare(f):
        # Like the real console: after the first frame, no parameter sets are repeated.
        parts = re.split(rb"(?=\x00\x00\x01)", f)
        return b"".join(p for p in parts[1:] if p[3] & 31 in (1, 5))
    for f in data.split(aud)[1:]:
        packet(b"V", aud + f if n == 0 else bare(aud + f)); n += 1; packet(b"A", tone[(n % 60) * 3200:(n % 60) * 3200 + 3200]); time.sleep(max(0, t0 + n / 60 - time.time()))
    packet(b"J", b'{"event":"quit","code":12,"error":false,"reason":"Remote shutdown"}')
