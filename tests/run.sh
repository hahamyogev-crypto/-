#!/bin/bash
# Runs the installed program against a fake PS5 and checks that Hebrew came out.
set -e
O=/tmp/gta-he-test; mkdir -p $O; cd "$(dirname "$0")"
echo "--- helper: connection to nowhere must end with a clean 'quit' event"
printf '127.0.0.1 deadbeef 00000000000000000000000000000000 AQIDBAUGBwg= 720\n' > $O/in
( cat $O/in; sleep 5 ) | timeout 20 /opt/gta-he/ps5stream stream > $O/helper.out 2> $O/helper.err || true
rm $O/in; grep -aq '"event":"quit"' $O/helper.out || { cat $O/helper.err; exit 1; }
echo "--- network output parts"
P=/opt/gta-he/venv/bin/python
C=$PWD/clip.h264
(cd /opt/gta-he && $P -c "
import viewer, time
v = viewer.Viewer(lambda: None)
v.video(open('$C', 'rb').read(60000), True)
print('offer has video and sound:', all(m in v.offer() for m in ('H264/90000', 'OPUS/48000')))
v.close()") | tee $O/offer.log; grep -q "sound: True" $O/offer.log
echo "--- full run"
$P fake_ps5.py discovery > $O/ps5.log 2>&1 & D=$!
mkdir -p $O/state
echo '{"account":"AQIDBAUGBwg=","regist_key":"deadbeef","rp_key":"00000000000000000000000000000000","ip":"127.0.0.1","id":"AABB","name":"Test"}' > $O/state/ps5.json
SOURCE=remote PS5STREAM="$P $PWD/fake_ps5.py" STATE_FILE=$O/state/ps5.json PS5_BROADCAST=127.0.0.1 WEB_PORT=8099 \
FAKE_PADS=1 TEST_H264=$PWD/clip.h264 PYTHONUNBUFFERED=1 \
VIDEO_SINK="videoconvert ! videorate drop-only=true ! video/x-raw,framerate=1/1 ! pngenc ! multifilesink location=$O/KIND%03d.png sync=false" \
timeout 45 $P /opt/gta-he/app.py > $O/app.log 2>&1 || true
kill $D; rm -r $O/state; cat $O/app.log
grep -q "ms | Get in the car" $O/app.log && grep -q "ms | Where is the money" $O/app.log && grep -q woken $O/ps5.log
echo "--- passed"
