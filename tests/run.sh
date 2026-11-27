#!/usr/bin/env bash
# 无头测试：编译 src + tests 并运行。用法：./tests/run.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ZAN_HOME="${ZAN_HOME:-$HOME/Desktop/zan-lang}"
OUT=build/platform-tests
rm -f "$OUT"
mkdir -p build
"$ZAN_HOME/build/zanc" tests src --auto-stdlib --package-project "$ZAN_HOME" --publish --link-mode static -o "$OUT" 2>&1 \
  | grep -v -E "debug info with an invalid version|duplicate libraries|nounwind|^Optimization report|^  (Escape|ARC|DCE|Devirt):|static-driver library|^Published" || true
test -x "$OUT"
"$OUT"
