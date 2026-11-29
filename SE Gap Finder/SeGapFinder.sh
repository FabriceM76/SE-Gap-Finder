#!/bin/bash
# SE Gap Finder - Subtitle Edit plugin launcher for macOS (also works on Linux).
# Copyright (c) 2026 Fabrice B. MOUVEAU. MIT License (see LICENSE.txt).
#
# Subtitle Edit runs:  SeGapFinder.sh <request.json>
# This script runs:    python3 se_gap_finder.py --se-plugin <request.json>
# A copy whose name contains "Clear" (in "SE Gap Finder - Remove bookmarks") passes
# --se-plugin-clear instead. If Python is missing or fails, it writes an error
# response.json itself, so Subtitle Edit shows a readable message.

REQ="$1"
HERE="$(cd "$(dirname "$0")" && pwd)"
NAME="$(basename "$0")"
LOG="$HERE/launcher.log"

if [ -z "$REQ" ]; then
    echo "This is a Subtitle Edit plugin. Run it from Subtitle Edit's Plugins menu."
    exit 0
fi
RESP="$(dirname "$REQ")/response.json"

write_error() {
    # Subtitle Edit shows this message. Only when the script did not answer itself.
    [ -f "$RESP" ] && return 0
    msg=$(printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')
    printf '{"apiVersion":1,"status":"error","message":"%s"}' "$msg" > "$RESP"
}

MODE="--se-plugin"
case "$NAME" in
    *[Cc]lear*) MODE="--se-plugin-clear" ;;
esac

SCRIPT="$HERE/se_gap_finder.py"
if [ ! -f "$SCRIPT" ]; then
    SCRIPT="$HERE/../SE Gap Finder/se_gap_finder.py"
fi
if [ ! -f "$SCRIPT" ]; then
    write_error "SE Gap Finder: se_gap_finder.py is missing from the plugin folder. Re-install the plugin."
    exit 0
fi

# Apps started from the Dock get a minimal PATH: add the usual places of python3 and ffmpeg.
export PATH="/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:$PATH"
export PYTHONIOENCODING=utf-8

find_python() {
    # 1. the Python that INSTALL.command set up
    for f in "$HERE/python_path.txt" "$HERE/../SE Gap Finder/python_path.txt"; do
        if [ -f "$f" ]; then
            p="$(head -n 1 "$f")"
            if [ -x "$p" ]; then echo "$p"; return 0; fi
        fi
    done
    # 2. python.org, Homebrew (Apple silicon, Intel), MacPorts
    for p in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
             /opt/homebrew/bin/python3 /usr/local/bin/python3 /opt/local/bin/python3; do
        if [ -x "$p" ]; then echo "$p"; return 0; fi
    done
    # 3. anything else on the PATH
    p="$(command -v python3 2>/dev/null)"
    if [ -n "$p" ] && [ "$p" != "/usr/bin/python3" ]; then echo "$p"; return 0; fi
    # 4. Apple's /usr/bin/python3 is only a stub (it opens an install dialog) unless the
    #    Command Line Tools are installed
    if [ -x /usr/bin/python3 ]; then
        if [ "$(uname)" != "Darwin" ] || xcode-select -p >/dev/null 2>&1; then
            echo /usr/bin/python3
            return 0
        fi
    fi
    return 1
}

if ! PY="$(find_python)"; then
    write_error "SE Gap Finder needs Python 3. Install it from https://www.python.org/downloads/macos/ then run INSTALL.command in the plugin folder (see the README)."
    exit 0
fi

"$PY" -u "$SCRIPT" "$MODE" "$REQ" > "$LOG" 2>&1
code=$?
if [ "$code" -ne 0 ]; then
    write_error "SE Gap Finder: Python stopped with code $code. Run INSTALL.command in the plugin folder. Details are in launcher.log in the plugin folder."
else
    write_error "SE Gap Finder: Python finished without an answer. See launcher.log in the plugin folder."
fi
exit 0
