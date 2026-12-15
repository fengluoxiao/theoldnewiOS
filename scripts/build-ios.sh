#!/bin/bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
SDK=${1:-iphoneos}
case "$SDK" in
    iphoneos|iphonesimulator) ;;
    *) echo "Usage: $0 [iphoneos|iphonesimulator]" >&2; exit 2 ;;
esac
XCODE_VERSION=$(bash "$ROOT/scripts/xcode-version.sh")
SDK_VERSION=$(xcrun --sdk "$SDK" --show-sdk-version)
if [[ ! "$SDK_VERSION" =~ ^27\. ]]; then
    echo "Expected iOS 27 SDK, found $SDK_VERSION" >&2
    exit 1
fi
printf '%s\niOS SDK %s\n' "$XCODE_VERSION" "$SDK_VERSION"
if [ ! -f build/runtime/OLDNEWIOS_BUILD.json ]; then
    python3 scripts/prepare.py
fi
RUNTIME="$ROOT/build/runtime"
python3 scripts/check_callback_contracts.py --runtime "$RUNTIME" --output build/callback-contracts.json --check-critical
python3 scripts/audit_artwork_contracts.py --runtime "$RUNTIME" --output build/artwork-contracts.json
# The checked-in overlay lockfile pins the interpreter-only dependency graph.
cargo metadata --locked --no-deps --format-version 1 --manifest-path "$RUNTIME/Cargo.toml" >/dev/null
if cargo tree --manifest-path "$RUNTIME/Cargo.toml" --target aarch64-apple-ios | grep -iE 'dynarmic|oaknut'; then
    echo "Unexpected dynamic recompiler dependency" >&2
    exit 1
fi
sh "$RUNTIME/platform/ios/scripts/build-sdl-shared.sh" "$SDK"
sh "$RUNTIME/platform/ios/scripts/build-host.sh" "$SDK" Release
mkdir -p dist
cp "$RUNTIME/OLDNEWIOS_BUILD.json" dist/build-manifest.json
python3 - "$SDK" "$XCODE_VERSION" "$SDK_VERSION" <<'PY'
from pathlib import Path
import json, subprocess, sys
p = Path('dist/build-manifest.json')
d = json.loads(p.read_text())
d.update(commit=subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip(),
         sdk=sys.argv[1], xcode=sys.argv[2], sdk_version=sys.argv[3])
p.write_text(json.dumps(d, indent=2) + '\n')
PY
if [ "$SDK" = iphoneos ]; then
    APP="$RUNTIME/build/host-iphoneos/Build/Products/Release-iphoneos/OldNewiOS.app"
    test -d "$APP"
    STAGE=$(mktemp -d "${TMPDIR:-/tmp}/oldnewios-package.XXXXXX")
    trap 'rm -rf "$STAGE"' EXIT
    mkdir -p "$STAGE/Payload"
    ditto "$APP" "$STAGE/Payload/OldNewiOS.app"
    cp dist/build-manifest.json "$STAGE/Payload/OldNewiOS.app/oldnewios-build.json"
    cp THIRD_PARTY.md "$STAGE/Payload/OldNewiOS.app/THIRD_PARTY.md"
    cp LICENSE "$STAGE/Payload/OldNewiOS.app/LICENSE"
    (cd "$STAGE" && /usr/bin/zip -qry "$ROOT/dist/OldNewiOS-unsigned.ipa" Payload)
    python3 scripts/verify_ipa.py dist/OldNewiOS-unsigned.ipa
    (cd dist && shasum -a 256 OldNewiOS-unsigned.ipa > OldNewiOS-unsigned.ipa.sha256)
else
    APP="$RUNTIME/build/host-iphonesimulator/Build/Products/Release-iphonesimulator/OldNewiOS.app"
    test -d "$APP"
    cp dist/build-manifest.json "$APP/oldnewios-build.json"
    ditto -c -k --keepParent "$APP" "$ROOT/dist/OldNewiOS-simulator.zip"
fi
