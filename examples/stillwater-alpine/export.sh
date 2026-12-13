#!/bin/sh
# Run from the directory containing master/000.png through 047.png.
set -eu
ffmpeg -nostdin -n -v error -framerate 24 -start_number 0 -i master/%03d.png -frames:v 48 \
    -vf 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1' -colorspace bt709 \
    -color_trc bt709 -color_primaries bt709 -c:v libx264 -crf 11 -preset slow -threads:v 4 \
    -movflags +faststart -an 'Crossing.mp4'
