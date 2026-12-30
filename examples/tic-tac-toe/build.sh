#!/bin/sh
# Proves the rules in game.ulf again and makes game.js, game.wasm and the proof receipt for the page.
# Only needed after a change in game.ulf. Needs wasm-ld, or the Docker image ulf-linux-tools:wasm that has it.
set -e
cd "$(dirname "$0")"
if command -v wasm-ld >/dev/null; then
  out=$(mktemp -d)
  ../../bin/ulf build game.ulf --lib --target browser --functions can_play,won,full,best_move -o "$out/game"
  cp "$out"/game/game.js "$out"/game/game.wasm "$out"/game/*.proof.json .
else
  docker run --rm --cpus 3 -v "$(cd ../.. && pwd)":/ulf:ro -v "$PWD":/game ulf-linux-tools:wasm sh -ec \
    'mkdir /tmp/w && cd /tmp/w && cp -R /ulf/ulf /ulf/bin /game/game.ulf . && python3 -B bin/ulf build game.ulf --lib --target browser --functions can_play,won,full,best_move -o game && cp game/game.js game/game.wasm game/*.proof.json /game/'
fi
