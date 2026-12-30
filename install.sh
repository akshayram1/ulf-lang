#!/bin/sh
# Installs ulf and everything it needs into ~/.ulf. No admin rights.
#   ./install.sh             ulf, Blood and Z3
#   ./install.sh --small     without Z3 (rules in your code will not be proved)
# Run it again to update. To uninstall, delete the ~/.ulf folder.
set -eu
umask 022

home="${ULF_HOME:-$HOME/.ulf}"
here="$(cd "$(dirname "$0")" && pwd)"
small=no
for a in "$@"; do
    case "$a" in
        --small) small=yes ;;
        *) echo "unknown option: $a (only --small exists)" >&2; exit 2 ;;
    esac
done

[ -f "$here/ulf/cli.py" ] || { echo "run this from the ulf folder you downloaded" >&2; exit 1; }

need=""
command -v clang >/dev/null 2>&1 || need="clang"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1 || need="$need python3"
if [ -n "$need" ]; then
    if [ "$(uname)" = Darwin ]; then
        echo "Apple's free developer tools are needed (missing: $need). Opening Apple's installer."
        echo "When it finishes, run ./install.sh again."
        xcode-select --install 2>/dev/null || true
    else
        echo "Please install these with your package manager, then run this again: $need (Python 3.9+, Clang 16+)" >&2
    fi
    exit 1
fi

echo "installing ulf into $home"
mkdir -p "$home/bin" "$home/tools" "$home/app"
for d in ulf bin skills examples LICENSE README.md; do cp -R "$here/$d" "$home/app/"; done
python3 -m compileall -q --invalidation-mode checked-hash "$home/app/ulf"
ln -sf ../app/bin/ulf "$home/bin/ulf"

[ -x "$home/tools/blood/blood" ] || "$home/bin/ulf" add blood
if [ "$small" = no ] && [ ! -x "$home/tools/z3/bin/z3" ]; then "$home/bin/ulf" add z3; fi

"$home/bin/ulf" doctor
case ":$PATH:" in
    *":$home/bin:"*) echo "Done. Try: ulf new hello.ulf" ;;
    *) echo
       echo "Done. One last step, so your terminal finds the ulf command:"
       if [ "$(basename "${SHELL:-sh}")" = zsh ]; then rc="~/.zshrc"; else rc="~/.profile"; fi
       echo "  echo 'export PATH=\"$home/bin:\$PATH\"' >> $rc && . $rc" ;;
esac
