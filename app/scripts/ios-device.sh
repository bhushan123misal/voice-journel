#!/bin/bash
# Builds the app and installs it on the iPhone plugged into this Mac (step 3.2). It is
# signed with my free Apple ID (SPEC 9), so the install stops opening after 7 days;
# running this again renews it and keeps the app's data.
#
# Before the first run:
#   - Xcode from the App Store, opened once so it installs its components.
#   - My Apple ID in Xcode, Settings, Accounts.
#   - The iPhone plugged in and unlocked, "Trust This Computer" accepted, and Developer
#     Mode on (Settings, Privacy & Security; it shows up after the phone meets Xcode).
#
#   app/scripts/ios-device.sh         # Release: the app carries its own code
#   app/scripts/ios-device.sh debug   # Debug: loads its code from `npx expo start` here
#
# After the first install, on the phone: Settings, General, VPN & Device Management,
# trust my Apple ID's developer certificate.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d /opt/homebrew/opt/node@24/bin ] && PATH="/opt/homebrew/opt/node@24/bin:$PATH"
export EXPO_NO_TELEMETRY=1 LANG=en_US.UTF-8
# Use the App Store Xcode even while xcode-select still points at the command line tools.
if [ -z "${DEVELOPER_DIR:-}" ] && [ -d /Applications/Xcode.app/Contents/Developer ]; then
  export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
command -v npx > /dev/null || { echo "Node 24 is missing: brew install node@24"; exit 1; }
xcodebuild -version > /dev/null 2>&1 \
  || { echo "Xcode is missing. Install it from the App Store and open it once."; exit 1; }
[ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-audit --no-fund
config=Release
[ "${1:-}" = debug ] && config=Debug
exec npx expo run:ios --device --configuration "$config"
