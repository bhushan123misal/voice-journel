#!/bin/bash
# Laptop trial: runs the app's dev server in Docker (this Mac has no Node) for the free
# Expo Go app on the iPhone. Scan the QR code it prints with the iPhone's camera. The
# phone must be on the same Wi-Fi as the Mac.
#
# Expo Go has every library the app uses, so no Xcode is needed. It cannot record with
# the screen locked and does not open voicediary:// links; those need the real build.
#
# On a real iPhone, Expo Go opens a project only when it and the Expo CLI are signed in
# to the same (free) Expo account. Once:   app/scripts/expo-go.sh login
# The sign-in is kept in ~/.expo on the Mac, so the container can use it every time.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p "$HOME/.expo"
EXPO_HOME=(-v "$HOME/.expo":/root/.expo)
case "${1:-}" in
  login|logout|whoami)
    # The container has no browser, so login asks for the username and password here.
    extra=()
    [ "$1" = login ] && extra=(--no-browser)
    exec docker run --rm -it "${EXPO_HOME[@]}" -v "$PWD":/app -w /app -e EXPO_NO_TELEMETRY=1 \
      node:24-trixie-slim npx expo "$1" ${extra[@]+"${extra[@]}"} ;;
esac
LAN_IP="${LAN_IP:-$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)}"
[ -n "$LAN_IP" ] || { echo "No Wi-Fi address found. Set LAN_IP=<the Mac's address>."; exit 1; }
exec docker run --rm -it -p "$LAN_IP:8081:8081" "${EXPO_HOME[@]}" -v "$PWD":/app -w /app \
  -e REACT_NATIVE_PACKAGER_HOSTNAME="$LAN_IP" -e EXPO_NO_TELEMETRY=1 \
  node:24-trixie-slim sh -c '[ -d node_modules ] || npm ci --no-audit --no-fund; npx expo start --go --lan'
