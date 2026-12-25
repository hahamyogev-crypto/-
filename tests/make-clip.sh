#!/bin/bash
# 12 s of moving 720p60 video with two English subtitles, encoded the way a console does.
set -e
F=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
T="fontfile=$F:fontsize=26:fontcolor=white:borderw=3:bordercolor=black:x=(w-tw)/2:y=600"
ffmpeg -loglevel error -y -f lavfi -i "testsrc2=s=1280x720:r=60:d=12,eq=brightness=-0.35" -vf \
 "drawtext=$T:text='Get in the car. We have to go.':enable='between(t,1,6)',drawtext=$T:text='Where is the money?':enable='between(t,7,11)'" \
 -c:v libx264 -preset veryfast -tune zerolatency -bf 0 -pix_fmt yuv420p -x264-params aud=1:keyint=120:slices=1 -f h264 "$1"
