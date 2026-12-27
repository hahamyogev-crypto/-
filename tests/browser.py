"""Real Chrome opens /watch and must show moving video, sound and Hebrew."""
import json, os, subprocess, sys, time, urllib.request
from playwright.sync_api import sync_playwright
here = os.path.dirname(os.path.abspath(__file__)); os.makedirs("/tmp/st", exist_ok=True)
json.dump({"account": "AQIDBAUGBwg=", "regist_key": "deadbeef", "rp_key": "00" * 16, "ip": "127.0.0.1", "id": "AABB", "name": "T"}, open("/tmp/st/ps5.json", "w"))
e = dict(os.environ, SOURCE="remote", PS5STREAM=f"python3 {here}/fake_ps5.py", STATE_FILE="/tmp/st/ps5.json", PS5_BROADCAST="127.0.0.1", WEB_PORT="8099", FAKE_PADS="1", PYTHONUNBUFFERED="1", TEST_H264=sys.argv[1])
d = subprocess.Popen(["python3", f"{here}/fake_ps5.py", "discovery"])
log = open("app.log", "w"); a = subprocess.Popen(["python3", f"{here}/../app.py"], env=e, stdout=log, stderr=log)
try:
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome"); g = b.new_page(viewport={"width": 1280, "height": 720})
        g.on("console", lambda m: print("console:", m.text)); time.sleep(2)
        g.add_init_script("const F=fetch;window.fetch=async(u,o)=>{const r=await F(u,o);if(/watch|answer/.test(u)){console.log(u,o.body,await r.clone().text())}return r}")
        g.goto("http://127.0.0.1:8099/watch"); best = {}
        for i in range(60):
            time.sleep(0.5)
            s = g.evaluate("""async()=>{const v=document.getElementById('v');let o={w:v.videoWidth,h:v.videoHeight,t:v.currentTime,sub:document.getElementById('sub').textContent,info:document.getElementById('info').textContent};
              if(pc){(await pc.getStats()).forEach(r=>{if(r.type==='inbound-rtp'&&r.kind==='video'){o.fps=r.framesPerSecond;o.dec=r.framesDecoded;o.drop=r.framesDropped;o.delay=r.jitterBufferEmittedCount?Math.round(1000*r.jitterBufferDelay/r.jitterBufferEmittedCount):0}
              if(r.type==='inbound-rtp'&&r.kind==='audio')o.energy=r.totalAudioEnergy})}return o}""")
            if i % 4 == 0 or s["sub"]: print(s, flush=True)
            if s["t"] > 0.5 and g.is_visible("#go"): g.click("#go")
            if s["sub"] and (s.get("dec") or 0) > 60 and s.get("energy", 0) > 0:
                best = s; g.screenshot(path="watch.png"); break
        assert best and best["w"] == 1280 and best["energy"] > 0, best
        print("PASSED")
finally:
    a.kill(); d.kill(); log.close(); print(open("app.log").read()[-6000:])
