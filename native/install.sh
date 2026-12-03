#!/bin/sh
# Registers the PageReader native messaging host with Chrome and Chromium for this user, so the extension's
# "Start server" button can launch server.py. Run again if the extension folder moves (its ID changes).
# Writes only io.github.thewhitewater.pagereader.json in each browser's NativeMessagingHosts folder; safe to re-run.
#   sh native/install.sh [extension-id]
# NATIVE_HOSTS_DIR=<dir> registers into that folder only, e.g. <profile>/NativeMessagingHosts for a browser
# started with --user-data-dir=<profile>.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
EXT_DIR=$(cd "$HERE/../extension" && pwd)
# an unpacked extension's ID is derived from its folder path
ID=${1:-$(python3 -c "import hashlib,sys; h=hashlib.sha256(sys.argv[1].encode()).hexdigest()[:32]; print(''.join(chr(97+int(c,16)) for c in h))" "$EXT_DIR")}
chmod +x "$HERE/pagereader_host.py"
DONE=0
register() {
  mkdir -p "$1"
  cat > "$1/io.github.thewhitewater.pagereader.json" <<JSON
{
  "name": "io.github.thewhitewater.pagereader",
  "description": "Starts the PageReader TTS server",
  "path": "$HERE/pagereader_host.py",
  "type": "stdio",
  "allowed_origins": ["chrome-extension://$ID/"]
}
JSON
  echo "installed: $1/io.github.thewhitewater.pagereader.json (extension $ID)"
  DONE=1
}
if [ -n "${NATIVE_HOSTS_DIR:-}" ]; then
  register "$NATIVE_HOSTS_DIR"
else
  for DIR in "$HOME/.config/google-chrome/NativeMessagingHosts" "$HOME/.config/chromium/NativeMessagingHosts"; do
    [ -d "$(dirname "$DIR")" ] || continue
    register "$DIR"
  done
fi
if [ "$DONE" = 0 ]; then
  echo "no ~/.config/google-chrome or ~/.config/chromium yet: start Chrome once, then run: sh native/install.sh" >&2
fi
