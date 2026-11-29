#!/bin/bash
# SE Gap Finder - one-time setup on a Mac.
# Copyright (c) 2026 Fabrice B. MOUVEAU. MIT License (see LICENSE.txt).
#
# Run it from Terminal (works even when macOS blocks downloaded files):
#     bash   <drag this file into the Terminal window>   <press Return>
# Optional: give a specific Python as the second word:  bash INSTALL.command /path/to/python3

cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
SIBLING="$HERE/../SE Gap Finder - Remove bookmarks"

finish() {
    echo
    read -r -p "Press Return to close this window. " _
    exit "$1"
}

echo "SE Gap Finder - setting up on this computer"
echo "------------------------------------------"

# 1. Unblock the downloaded files (macOS quarantine) and make the launchers runnable.
for d in "$HERE" "$SIBLING"; do
    [ -d "$d" ] || continue
    if command -v xattr >/dev/null 2>&1; then
        xattr -dr com.apple.quarantine "$d" 2>/dev/null
    fi
    chmod +x "$d"/*.sh "$d"/*.command 2>/dev/null
done
echo "Plugin files unblocked."

# 2. Find Python 3 (same order as the plugin launcher).
PY="$1"
if [ -z "$PY" ]; then
    for p in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
             /opt/homebrew/bin/python3 /usr/local/bin/python3 /opt/local/bin/python3; do
        if [ -x "$p" ]; then PY="$p"; break; fi
    done
fi
if [ -z "$PY" ] && [ -x /usr/bin/python3 ]; then
    if [ "$(uname)" != "Darwin" ] || xcode-select -p >/dev/null 2>&1; then
        PY=/usr/bin/python3
    fi
fi
if [ -z "$PY" ] || ! "$PY" -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" 2>/dev/null; then
    echo
    echo "Python 3 is not installed (or is older than 3.8)."
    echo "Install it from https://www.python.org/downloads/macos/"
    echo "(the 'macOS 64-bit universal2 installer'), then run this setup again."
    if command -v open >/dev/null 2>&1; then
        open "https://www.python.org/downloads/macos/"
    fi
    finish 1
fi
echo "Python: $PY ($("$PY" --version 2>&1))"

# 3. Install the packages. numpy is required; onnxruntime (voice check) is recommended.
pip_install() {
    "$PY" -m pip install --upgrade "$1" \
    || "$PY" -m pip install --user --upgrade "$1" \
    || "$PY" -m pip install --user --break-system-packages --upgrade "$1"
}
if ! "$PY" -m pip --version >/dev/null 2>&1; then
    "$PY" -m ensurepip --upgrade >/dev/null 2>&1
fi
echo
echo "Installing numpy..."
pip_install numpy
echo
echo "Installing onnxruntime (voice check)..."
pip_install onnxruntime

# 4. Check and remember this Python for the plugin.
echo
if ! "$PY" -c "import numpy" 2>/dev/null; then
    echo "PROBLEM: numpy could not be installed for $PY."
    echo "The plugin cannot run. Send a screenshot of this window to whoever supports the plugin."
    finish 1
fi
echo "$PY" > "$HERE/python_path.txt"
echo "OK  numpy"
if "$PY" -c "import onnxruntime" 2>/dev/null; then
    echo "OK  onnxruntime: voice check on"
else
    echo "--  onnxruntime is not available for this Python version: the plugin will use loudness only"
    echo "    (it works, but music or noise may be reported as speech)."
fi
if "$PY" -c "import tkinter; tkinter.Tcl()" 2>/dev/null; then
    echo "OK  tkinter: progress window on"
else
    echo "--  tkinter missing: no progress window (the plugin still works)."
fi
if [ -x "$HOME/.config/Subtitle Edit/ffmpeg/ffmpeg" ] || command -v ffmpeg >/dev/null 2>&1 \
   || [ -x /opt/homebrew/bin/ffmpeg ] || [ -x /usr/local/bin/ffmpeg ]; then
    echo "OK  ffmpeg found"
else
    echo "--  ffmpeg not found yet: open a video in Subtitle Edit once and let it download ffmpeg."
fi
echo
echo "Done. Restart Subtitle Edit: the Plugins menu now has 'Find uncovered speech (gaps)'."
finish 0
