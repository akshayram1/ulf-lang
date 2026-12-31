#!/bin/bash
# Makes aksha-9.mp4 from the two .ulf programs: ./make.sh [width height]
set -euo pipefail
cd "$(dirname "$0")"
W=${1:-1280}; H=${2:-536}
ulf=../../bin/ulf
"$ulf" build film.ulf -o film --no-verify
"$ulf" build sound.ulf -o sound --no-verify
mkdir -p parts
# 48 parts of 20 frames, 8 at a time
seq 0 47 | xargs -P 8 -I{} bash -c 'a=$(({}*20)); ./film $a $((a+19)) 1 '"$W $H"' | ffmpeg -v error -y -f image2pipe -framerate 24 -i - -c:v libx264 -crf 17 -preset slow -pix_fmt yuv420p parts/$(printf %02d {}).mp4'
for i in $(seq -f %02g 0 47); do echo "file '$i.mp4'"; done > parts/list.txt
./sound > sound.wav
ffmpeg -v error -y -f concat -safe 0 -i parts/list.txt -i sound.wav -c:v copy -c:a aac -b:a 192k -movflags +faststart -shortest aksha-9.mp4
