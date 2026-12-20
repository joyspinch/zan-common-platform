#!/usr/bin/env bash
# 无头测试：编译 src + tests 并运行。用法：./tests/run.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ZAN_HOME="${ZAN_HOME:-$(cd "$(dirname "$0")" && while [ "$PWD" != "/" ] && [ ! -d "$PWD/zan-lang" ]; do cd ..; done; [ -d "$PWD/zan-lang" ] && echo "$PWD/zan-lang" || echo "$HOME/Desktop/zan-lang")}"
ZAN_PACKAGES_DIR="${ZAN_PACKAGES_DIR:-$(dirname "$ZAN_HOME")/zan-packages-split}"
ZAN_PKG_ARGS=()
[ -d "$ZAN_PACKAGES_DIR" ] && ZAN_PKG_ARGS=(--pkg-dir "$ZAN_PACKAGES_DIR")
OUT=build/platform-tests
rm -f "$OUT"
mkdir -p build
"$ZAN_HOME/build/zanc" tests src --auto-stdlib --package-project "$ZAN_HOME" "${ZAN_PKG_ARGS[@]}" --publish --no-strict-null --link-mode static -o "$OUT" 2>&1 \
  | grep -v -E "debug info with an invalid version|duplicate libraries|nounwind|^Optimization report|^  (Escape|ARC|DCE|Devirt):|static-driver library|^Published" || true
test -x "$OUT"
"$OUT"
