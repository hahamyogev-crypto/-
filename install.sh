#!/bin/bash
# Run on Raspberry Pi OS Lite 64-bit (Pi 4 / Pi 5): sudo bash install.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
cd "$(dirname "$0")"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends python3-gi python3-venv python3-numpy python3-opencv \
  gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-alsa gstreamer1.0-x tesseract-ocr tesseract-ocr-eng \
  v4l-utils alsa-utils fonts-dejavu-core ca-certificates
D=/opt/gta-he
mkdir -p $D/model
install -m 644 app.py textproc.py usbmode.py setup-capture.sh $D/
[ -d $D/venv ] || python3 -m venv --system-site-packages $D/venv
$D/venv/bin/pip install --no-cache-dir ctranslate2 sentencepiece
[ -f $D/model/model/model.bin ] || python3 get-model.py $D/model
$D/venv/bin/python -c "
import sys; sys.path.insert(0, '$D')
import app; print('test translation:', app.Translator()('Get in the car. We have to go.'))"
[ -f /boot/firmware/gta-he.conf ] || cp gta-he.conf /boot/firmware/gta-he.conf
C=/boot/firmware/config.txt
grep -q '^dtoverlay=tc358743' $C || printf '\n[pi5]\ndtoverlay=tc358743,4lane=1\n[pi4]\ndtoverlay=tc358743\n[all]\ndtoverlay=tc358743-audio\n' >> $C
L=/boot/firmware/cmdline.txt
grep -q 'video=HDMI-A-1' $L || sed -i '1s/$/ video=HDMI-A-1:1920x1080@60/' $L
install -m 644 gta-he.service /etc/systemd/system/
systemctl enable gta-he.service
apt-get clean
echo "Done. Reboot to start."
