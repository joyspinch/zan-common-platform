#!/usr/bin/env bash
# 交叉目标类型检查 + 代码生成（不运行）：Windows / Linux 显示层。
set -euo pipefail
cd "$(dirname "$0")/.."
ZAN_HOME="${ZAN_HOME:-$(cd "$(dirname "$0")" && while [ "$PWD" != "/" ] && [ ! -d "$PWD/zan-lang" ]; do cd ..; done; [ -d "$PWD/zan-lang" ] && echo "$PWD/zan-lang" || echo "$HOME/Desktop/zan-lang")}"
ZAN_PACKAGES_DIR="${ZAN_PACKAGES_DIR:-$(dirname "$ZAN_HOME")/zan-packages-split}"
ZAN_PKG_ARGS=()
[ -d "$ZAN_PACKAGES_DIR" ] && ZAN_PKG_ARGS=(--pkg-dir "$ZAN_PACKAGES_DIR")
mkdir -p build
for t in win-x64 linux-x64; do
  echo "== $t (DisplayWin/DisplayX11 + 桩)"
  rm -f "build/xcheck-$t.ll"
  "$ZAN_HOME/build/zanc" xcheck/Stub.zan src/DisplayTypes.zan src/DisplayWin.zan src/DisplayX11.zan \
      --auto-stdlib --package-project "$ZAN_HOME" "${ZAN_PKG_ARGS[@]}" --target "$t" -o "build/xcheck-$t.ll" 2>&1 | grep -E "error" || true
  test -s "build/xcheck-$t.ll" && echo "   ok: build/xcheck-$t.ll"
done
echo "== linux-x64 全量（src + tests → LLVM IR；本机缺 Linux sysroot，-ldl/-lpthread/-lm 链接不了，所以只到 IR）"
rm -f build/xcheck-linux-full.ll
"$ZAN_HOME/build/zanc" tests src --auto-stdlib --package-project "$ZAN_HOME" "${ZAN_PKG_ARGS[@]}" --target linux-x64 -o build/xcheck-linux-full.ll 2>&1 | grep -E "error" || true
test -s build/xcheck-linux-full.ll && echo "   ok: build/xcheck-linux-full.ll"
echo "（win-x64 全量目前被引擎 Win32Shell.Present.zan 的 AtomicInt 报错挡住，与本目录无关，ddz 同样复现）"
