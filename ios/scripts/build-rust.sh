#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
REPO=$(CDPATH= cd -- "$ROOT/../.." && pwd)
TARGET=${1:-aarch64-apple-ios}
CONFIGURATION=${2:-Release}
RUST_OPERATION=${3:-build}
case "$RUST_OPERATION" in
    build|check) ;;
    *) echo "Unsupported Rust operation: $RUST_OPERATION" >&2; exit 2 ;;
esac
case "$TARGET" in
    aarch64-apple-ios) SDK=iphoneos; RUSTFLAGS_VAR=CARGO_TARGET_AARCH64_APPLE_IOS_RUSTFLAGS ;;
    aarch64-apple-ios-sim) SDK=iphonesimulator; RUSTFLAGS_VAR=CARGO_TARGET_AARCH64_APPLE_IOS_SIM_RUSTFLAGS ;;
    *) echo "Unsupported Rust target: $TARGET" >&2; exit 2 ;;
esac
case "$CONFIGURATION" in
    Release) PROFILE=release ;;
    Debug) PROFILE=debug ;;
    *) echo "Unsupported configuration: $CONFIGURATION" >&2; exit 2 ;;
esac
SDKROOT=$(xcrun --sdk "$SDK" --show-sdk-path)
DEVELOPER_DIR=${DEVELOPER_DIR:-$(xcode-select -p)}
CARGO_TARGET_DIR="$REPO/build/rust-ios-native"
CMAKE_TOOLCHAIN_FILE="$ROOT/cmake/TouchHLEiOS.cmake"
CMAKE_GENERATOR=Ninja
CMAKE="$ROOT/scripts/cmake-ios.sh"
IPHONEOS_DEPLOYMENT_TARGET=15.0
SDL_LIB_DIR="$REPO/build/sdl-shared-$SDK/install/lib"
test -f "$SDL_LIB_DIR/libSDL2-2.0.0.dylib"
chmod +x "$CMAKE"
export SDKROOT DEVELOPER_DIR CARGO_TARGET_DIR CMAKE_TOOLCHAIN_FILE CMAKE_GENERATOR CMAKE IPHONEOS_DEPLOYMENT_TARGET
export CFLAGS="${CFLAGS:-} -ffile-prefix-map=$REPO=/src -fdebug-prefix-map=$REPO=/src"
export CXXFLAGS="${CXXFLAGS:-} -ffile-prefix-map=$REPO=/src -fdebug-prefix-map=$REPO=/src"
FLAGS="-C link-arg=-L$SDL_LIB_DIR -C link-arg=-Wl,-rpath,@executable_path/Frameworks -C link-arg=-Wl,-rpath,@loader_path -C link-arg=-Wl,-install_name,@rpath/liboldnewios_core.dylib --remap-path-prefix=$REPO=/src"
for framework in AVFoundation AudioToolbox CoreBluetooth CoreGraphics CoreHaptics CoreMotion Foundation GameController Metal OpenGLES QuartzCore UIKit; do
    FLAGS="$FLAGS -C link-arg=-framework -C link-arg=$framework"
done
set -- "$RUST_OPERATION" --locked --manifest-path "$ROOT/rust-entry/Cargo.toml" --target "$TARGET"
if [ "$CONFIGURATION" = Release ]; then set -- "$@" --release; fi
env "$RUSTFLAGS_VAR=$FLAGS" cargo "$@"
if [ "$RUST_OPERATION" = build ]; then
    python3 "$ROOT/scripts/fix-linkedit-alignment.py" "$CARGO_TARGET_DIR/$TARGET/$PROFILE/liboldnewios_core.dylib"
fi
