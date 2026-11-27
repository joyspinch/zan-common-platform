交叉类型检查用桩：Zan.Gui 目前在 macOS 上交叉编 win-x64 会在引擎内部报错（Win32Shell.Present.zan AtomicInt），
所以 Windows 版 DisplayWin.zan 单独配一个不依赖 Gui 的 Display 桩来做类型检查 + 代码生成。见 xcheck/xcheck.sh。
