#!/bin/sh
# Builds the version without a server, and puts everything a free Static Space needs into static/space/
set -e
cd "$(dirname "$0")/.."
docker build --platform linux/arm64 -f linux/Dockerfile --target browser -o static/space ../..
cp bill.ulf web/index.html web/style.css web/app.js static/backend.js static/README.md static/space/
echo "ready: $(pwd)/static/space"
