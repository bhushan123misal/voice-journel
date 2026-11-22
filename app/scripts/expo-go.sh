#!/bin/bash
# Laptop trial: runs the app's dev server in Docker (this Mac has no Node) for the free
# Expo Go app on the iPhone. Scan the QR code it prints with the iPhone's camera. The
# phone must be on the same Wi-Fi as the Mac.
#
# Expo Go has every library the app uses, so no Xcode is needed. It cannot record with
# the screen locked and does not open voicediary:// links; those need the real build.
set -euo pipefail
cd "$(dirname "$0")/.."
LAN_IP="${LAN_IP:-$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)}"
[ -n "$LAN_IP" ] || { echo "No Wi-Fi address found. Set LAN_IP=<the Mac's address>."; exit 1; }
exec docker run --rm -it -p "$LAN_IP:8081:8081" -v "$PWD":/app -w /app \
  -e REACT_NATIVE_PACKAGER_HOSTNAME="$LAN_IP" -e EXPO_NO_TELEMETRY=1 \
  node:24-trixie-slim sh -c '[ -d node_modules ] || npm ci --no-audit --no-fund; npx expo start --go --lan'
