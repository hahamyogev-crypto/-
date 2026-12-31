#!/bin/bash
# Run on Raspberry Pi OS Lite 64-bit (Pi 4 / Pi 5): sudo bash install.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
cd "$(dirname "$0")"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends python3-gi python3-venv python3-numpy python3-opencv \
  gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
  gir1.2-gst-plugins-bad-1.0 gstreamer1.0-nice avahi-daemon gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-alsa gstreamer1.0-x tesseract-ocr tesseract-ocr-eng \
  gstreamer1.0-libav bluez rfkill network-manager v4l-utils alsa-utils fonts-dejavu-core ca-certificates
D=/opt/gta-he
mkdir -p $D/model
install -m 644 app.py video.py remote.py viewer.py watch.html ps5.py web.py wifi.py textproc.py usbmode.py setup-capture.sh $D/

# Remote Play helper, built on chiaki-ng's library at a fixed version
if [ ! -x $D/ps5stream ]; then
  apt-get install -y --no-install-recommends git cmake build-essential pkg-config protobuf-compiler \
    python3-protobuf python3-setuptools libprotobuf-dev libssl-dev libopus-dev libsdl2-dev \
    libjson-c-dev libminiupnpc-dev libevent-dev zlib1g-dev libpsl-dev
  B=$(mktemp -d)
  git init -q $B/chiaki
  git -C $B/chiaki fetch -q --depth 1 https://github.com/streetpea/chiaki-ng "$(cat ps5stream/CHIAKI_COMMIT)"
  git -C $B/chiaki checkout -q FETCH_HEAD
  git -C $B/chiaki submodule update -q --init --depth 1 third-party/nanopb third-party/jerasure third-party/gf-complete third-party/curl
  cmake -S ps5stream -B $B/build -DCHIAKI_DIR=$B/chiaki -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5
  cmake --build $B/build --target ps5stream -j"$(nproc)"
  install -m 755 "$(find $B/build -name ps5stream -type f -perm -u+x | head -1)" $D/ps5stream
  rm -rf $B
fi
[ -d $D/venv ] || python3 -m venv --system-site-packages $D/venv
$D/venv/bin/pip install --no-cache-dir ctranslate2 sentencepiece
[ -f $D/model/model/model.bin ] || python3 get-model.py $D/model
$D/venv/bin/python -c "
import sys; sys.path.insert(0, '$D')
import video; print('test translation:', video.Translator()('Get in the car. We have to go.'))"
[ -f /boot/firmware/gta-he.conf ] || cp gta-he.conf /boot/firmware/gta-he.conf
mkdir -p /boot/firmware/fix && cp fix/sitecustomize.py /boot/firmware/fix/
C=/boot/firmware/config.txt
grep -q '^dtoverlay=tc358743' $C || printf '\n[pi5]\ndtoverlay=tc358743,4lane=1\n[pi4]\ndtoverlay=tc358743\n[all]\ndtoverlay=tc358743-audio\n' >> $C
L=/boot/firmware/cmdline.txt
grep -q 'video=HDMI-A-1' $L || sed -i '1s/$/ video=HDMI-A-1:1920x1080@60/' $L
install -m 644 gta-he.service /etc/systemd/system/
# Lets phones and computers open http://gta-he.local
echo gta-he > /etc/hostname
sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tgta-he/' /etc/hosts
systemctl mask userconfig.service
systemctl enable gta-he.service bluetooth.service
apt-get clean
echo "Done. Reboot to start."
