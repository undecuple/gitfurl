#!/bin/sh
# Starts a virtual display when HEADLESS=1, then runs gitfurl with the given arguments.
set -eu
mkdir -p "$HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME"
if [ "${HEADLESS:-0}" = 1 ]; then
  exec xvfb-run -a -s "-screen 0 1280x800x24 -nolisten tcp" python3 -P -m gitfurl "$@"
fi
exec python3 -P -m gitfurl "$@"
