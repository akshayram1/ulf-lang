#!/bin/sh
# Proves the rules, builds the app and starts it. If a rule is broken, nothing starts.
set -e
cd "$(dirname "$0")"
../../bin/ulf build server.ulf -o smart-bill
exec ./smart-bill
