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
    for f in data.split(aud)[1:]:
        packet(b"V", aud + f); time.sleep(1 / 60)
    packet(b"J", b'{"event":"quit","code":12,"error":false,"reason":"Remote shutdown"}')
