#!/bin/bash
# Laptop trial: runs the app's dev server for the free Expo Go app on the iPhone. Scan
# the QR code it prints with the iPhone's camera. The phone must be on the same Wi-Fi
# as the Mac.
#
# Expo Go has every library the app uses, so no Xcode is needed. It cannot record with
# the screen locked and does not open voicediary:// links; those need the real build.
#
# On a real iPhone, Expo Go opens a project only when it and the Expo CLI are signed in
# to the same (free) Expo account. Once:   app/scripts/expo-go.sh login
# The sign-in is kept in ~/.expo on the Mac.
#
# With Node 24 on the Mac (Homebrew's node@24), everything runs on the Mac. Without it,
# it runs in Docker, with its own Linux node_modules in a Docker volume, so the two
# never mix.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d /opt/homebrew/opt/node@24/bin ] && PATH="/opt/homebrew/opt/node@24/bin:$PATH"
export EXPO_NO_TELEMETRY=1
LAN_IP="${LAN_IP:-$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)}"

if command -v npx > /dev/null; then
  case "${1:-}" in
    login) exec npx expo login --browser ;;
    logout|whoami) exec npx expo "$1" ;;
  esac
  [ -n "$LAN_IP" ] || { echo "No Wi-Fi address found. Set LAN_IP=<the Mac's address>."; exit 1; }
  [ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-audit --no-fund
  REACT_NATIVE_PACKAGER_HOSTNAME="$LAN_IP" exec npx expo start --go --lan
fi

mkdir -p "$HOME/.expo"
DOCKER=(docker run --rm -it -v "$HOME/.expo":/root/.expo -v "$PWD":/app
  -v voice-diary-app-node-modules:/app/node_modules -w /app -e EXPO_NO_TELEMETRY=1)
case "${1:-}" in
  login)
    # Sign in with the browser, which also works for Google sign-in. The container has
    # no browser, so a stand-in keeps the CLI from failing and it prints the link to
    # open. The sign-in page then sends the browser back to a port inside the
    # container, so the container shares the Mac's network (OrbStack allows this).
    exec "${DOCKER[@]}" --network host node:24-trixie-slim sh -c \
      'printf "#!/bin/sh\nexit 0\n" > /usr/local/bin/xdg-open; chmod +x /usr/local/bin/xdg-open;
       npx expo login --browser' ;;
  logout|whoami)
    exec "${DOCKER[@]}" node:24-trixie-slim npx expo "$1" ;;
esac
[ -n "$LAN_IP" ] || { echo "No Wi-Fi address found. Set LAN_IP=<the Mac's address>."; exit 1; }
exec "${DOCKER[@]}" -p "$LAN_IP:8081:8081" -e REACT_NATIVE_PACKAGER_HOSTNAME="$LAN_IP" \
  node:24-trixie-slim sh -c '[ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-audit --no-fund
    npx expo start --go --lan'
