#!/bin/bash
set -euo pipefail

# xcodebuild writes multiple lines. Read all output before selecting the first
# line: piping directly to head can close stdout while Foundation is writing,
# causing an NSFileHandle exception inside xcodebuild.
XCODE_OUTPUT=$(xcodebuild -version)
XCODE_VERSION=${XCODE_OUTPUT%%$'\n'*}
XCODE_VERSION=${XCODE_VERSION%$'\r'}
if [[ ! "$XCODE_VERSION" =~ ^Xcode\ 27\. ]]; then
    printf 'Xcode 27 is required; selected toolchain is: %s\n' "$XCODE_VERSION" >&2
    exit 1
fi
printf '%s\n' "$XCODE_VERSION"
