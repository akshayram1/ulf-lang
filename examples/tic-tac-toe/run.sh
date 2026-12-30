#!/bin/sh
# Opens the game on this computer: http://127.0.0.1:7870   (another port: PORT=8000 ./run.sh)
cd "$(dirname "$0")"
echo "open http://127.0.0.1:${PORT:-7870}   (stop with Ctrl+C)"
exec python3 -m http.server "${PORT:-7870}" --bind 127.0.0.1
