#!/bin/sh
# Developer ID sign + notarize OMR Desktop on a Mac (recipe of release 0.3.4).
# Must run inside the GUI launchd session (keychain access), not plain SSH:
#   1. sign_macos.sh app "<job>/OMR Desktop.app" <workdir>          (launchd job)
#   2. over SSH: ln -s /Applications <workdir>/stage/Applications
#      hdiutil create -volname "OMR Desktop" -srcfolder <workdir>/stage -ov -format UDZO <dmg>
#   3. sign_macos.sh dmg <dmg>                                       (launchd job)
# Launchd job: plist with ProgramArguments=[this script, args], RunAtLoad=true,
#   launchctl bootstrap gui/$(id -u) job.plist; read output in <workdir>/out-*.txt.
# hdiutil fails inside launchd ("Operation not permitted"), hence step 2 over SSH.
set -eu
ID="Developer ID Application: Havesomecode (B7Q8NZ5YZZ)"
PROFILE=${OMR_NOTARY_PROFILE:?set the notarytool keychain profile name}
HERE=$(cd "$(dirname "$0")" && pwd)

notarize() {
  xcrun notarytool submit "$1" --keychain-profile "$PROFILE" --wait --output-format json > "$1.notary.json"
  cat "$1.notary.json"; echo
  grep -q '"status":"Accepted"' "$1.notary.json"
  xcrun stapler staple "$2"
}

case "$1" in
app)
  W=$3; exec > "$W/out-app.txt" 2>&1
  rm -rf "$W/stage"; mkdir -p "$W/stage"
  ditto "$2" "$W/stage/OMR Desktop.app"
  APP="$W/stage/OMR Desktop.app"
  codesign -f -s "$ID" --timestamp --options runtime --entitlements "$HERE/sidecar-entitlements.plist" "$APP/Contents/MacOS/omr-engine"
  codesign -f -s "$ID" --timestamp --options runtime "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"
  ditto -c -k --keepParent --sequesterRsrc "$APP" "$W/app.zip"
  notarize "$W/app.zip" "$APP"
  spctl -a -t exec -vv "$APP"
  ;;
dmg)
  exec > "$(dirname "$2")/out-dmg.txt" 2>&1
  codesign -f -s "$ID" --timestamp "$2"
  notarize "$2" "$2"
  spctl -a -t open --context context:primary-signature -vv "$2"
  shasum -a 256 "$2"; stat -f %z "$2"
  ;;
*) echo "usage: $0 app <app> <workdir> | dmg <dmg>" >&2; exit 2 ;;
esac
echo "exit 0"
