#!/bin/bash
# Prepares a TC358743 HDMI input (X1300 / C790) on Raspberry Pi 4 or 5.
set -u
case "${SOURCE:-remote}" in usb|remote) exit 0;; esac
rm -f /run/gta-he.env

# Pi 4: two CSI lanes, one plain video device. 720p60 fits, 1080p60 does not.
for n in /sys/class/video4linux/video*/name; do
  grep -q '^unicam' "$n" 2>/dev/null || continue
  video=/dev/$(basename "$(dirname "$n")")
  if [ ! -e /run/gta-he.edid ]; then
    v4l2-ctl -d "$video" --set-edid=pad=0,type=hdmi || exit 1
    touch /run/gta-he.edid
    sleep 4
  fi
  t=$(v4l2-ctl -d "$video" --query-dv-timings) || { echo "no HDMI signal"; exit 1; }
  w=$(sed -n 's/.*Active width: *//p' <<<"$t"); h=$(sed -n 's/.*Active height: *//p' <<<"$t")
  [ "${h:-0}" -gt 0 ] || { echo "no HDMI signal"; exit 1; }
  [ "$h" -le 720 ] || { echo "input is ${w}x${h}: set the PS5 resolution to 720p"; exit 1; }
  v4l2-ctl -d "$video" --set-dv-bt-timings query || exit 1
  v4l2-ctl -d "$video" --set-fmt-video=width="$w",height="$h",pixelformat=RGB3 || exit 1
  printf 'CAP_W=%s\nCAP_H=%s\n' "$w" "$h" > /run/gta-he.env
  echo "ready: $video ${w}x${h}"
  exit 0
done

sub=""; media=""
for n in /sys/class/video4linux/v4l-subdev*/name; do
  grep -q tc358743 "$n" 2>/dev/null && sub=/dev/$(basename "$(dirname "$n")")
done
[ -z "$sub" ] && { echo "no TC358743 board, trying USB"; exit 0; }
for m in /dev/media*; do
  media-ctl -d "$m" -p 2>/dev/null | grep -q tc358743 && media=$m
done
[ -z "$media" ] && { echo "media device not found"; exit 1; }
entity=$(media-ctl -d "$media" -p | sed -n 's/^- entity [0-9]*: \(tc358743 [^ ]*\).*/\1/p' | head -1)

# Setting the EDID makes the console re-detect the "screen", so do it once per boot.
if [ ! -e /run/gta-he.edid ]; then
  v4l2-ctl -d "$sub" --set-edid=pad=0,type=hdmi || exit 1
  touch /run/gta-he.edid
  sleep 4
fi
v4l2-ctl -d "$sub" --set-dv-bt-timings query || { echo "no HDMI signal"; exit 1; }

fmt="fmt:RGB888_1X24/1920x1080 field:none colorspace:srgb"
set -e
media-ctl -d "$media" -r
media-ctl -d "$media" -l "'csi2':4 -> 'rp1-cfe-csi2_ch0':0 [1]"
media-ctl -d "$media" -V "'$entity':0 [$fmt]"
media-ctl -d "$media" -V "'csi2':0 [$fmt]"
media-ctl -d "$media" -V "'csi2':4 [$fmt]"
video=$(media-ctl -d "$media" -e rp1-cfe-csi2_ch0)
v4l2-ctl -d "$video" --set-fmt-video=width=1920,height=1080,pixelformat=RGB3
echo "ready: $video"
