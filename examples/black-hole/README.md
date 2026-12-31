# AKSHA-9: a black hole in ulf

A 40-second film. ulf code, written in its C section (`use c`), computes every pixel and every sound sample. No images, no 3D engine and no AI video.

![AKSHA-9 seen from far away](title.jpg)
![Light bending around the hole](ring.jpg)
![The last shot, close to the disk](close.jpg)

## How it works

For each pixel, `film.ulf` follows a ray of light backwards from the camera. Gravity bends the ray at every step, using the equation for a black hole that does not spin (Schwarzschild). The ray falls into the hole, crosses the glowing disk or escapes to the stars.

The ring around the hole is the far side of the disk. Its light is bent over and under the hole.

- `film.ulf` makes the pictures.
- `sound.ulf` makes the sound.
- `make.sh` renders 960 frames, eight programs at a time, and packs them with ffmpeg.

## Run it

You need ulf and [ffmpeg](https://ffmpeg.org).

One frame (numbers 0 to 959):

```sh
../../bin/ulf build film.ulf -o film --no-verify
./film 600 600 1 1280 536 | ffmpeg -y -f image2pipe -i - frame.png
```

The whole film, `aksha-9.mp4`. This took about 15 minutes on an 8-core Mac and uses every core:

```sh
./make.sh
```

## What is real and what is not

The bending of light follows real physics. The hole itself is invented: its colours, its warped disk and its three arms were chosen for looks. The thin photon ring is dimmed on purpose.

The film is **not fully proved**. The build uses `--no-verify`. `ulf check film.ulf` proves that small functions such as `smooth`, `wave` and `angle` cannot stop on overflow, division or list positions, but it cannot settle the large loops.
