#!/bin/sh
# Visits (path /) and downloads, newest day first.
cd "$(dirname "$0")" && npx wrangler d1 execute ulf-stats --remote \
  --command "SELECT day, path, count FROM hits ORDER BY day DESC, path LIMIT 90"
