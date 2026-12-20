#!/usr/bin/env bash
# 构建演示（语言包 demo/lang 内嵌为 lang/）：./demo/build.sh → build/platform-demo；DEMO_AUTO=1 build/platform-demo 自动自检
set -euo pipefail
cd "$(dirname "$0")/.."
ZAN_HOME="${ZAN_HOME:-$(cd "$(dirname "$0")" && while [ "$PWD" != "/" ] && [ ! -d "$PWD/zan-lang" ]; do cd ..; done; [ -d "$PWD/zan-lang" ] && echo "$PWD/zan-lang" || echo "$HOME/Desktop/zan-lang")}"
ZAN_PACKAGES_DIR="${ZAN_PACKAGES_DIR:-$(dirname "$ZAN_HOME")/zan-packages-split}"
ZAN_PKG_ARGS=()
[ -d "$ZAN_PACKAGES_DIR" ] && ZAN_PKG_ARGS=(--pkg-dir "$ZAN_PACKAGES_DIR")
OUT="${OUT:-build/platform-demo}"
mkdir -p build
rm -f "$OUT"
"$ZAN_HOME/build/zanc" demo src --embed demo/lang=lang --auto-stdlib --package-project "$ZAN_HOME" "${ZAN_PKG_ARGS[@]}" --publish --no-strict-null --link-mode static "$@" -o "$OUT" 2>&1 \
  | grep -v -E "debug info with an invalid version|duplicate libraries|nounwind|^Optimization report|^  (Escape|ARC|DCE|Devirt):|static-driver library|^Published|^note: retained" || true
test -x "$OUT"
