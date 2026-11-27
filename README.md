# common/platform —— 游戏共用平台核心层（namespace `Platform`）

所有游戏共用的"商业发行外围"：用户数据目录、原子存档、显示模式、持久化设置、按键重绑定、本地化格式化、OFL 字库烘焙。
**纯游戏侧 Zan 代码**（`[DllImport]` / `Interop.Load` 调系统 API），不改 `zan-lang`，符合 ZCSL 第 2(a) 条的规避建议（见 `../../ZAN-COMMERCIAL-AUDIT.md` §9）。

```
common/platform/
  src/            ← 游戏只引这个目录
    AppPaths.zan  SafeSave.zan  Checksum.zan
    Settings.zan  KeyRebind.zan  Keys.zan  Loc.zan
    Display.zan  DisplayTypes.zan  DisplayMac.zan  DisplayWin.zan  DisplayX11.zan  FrameLimiter.zan
  tests/          无头测试（./tests/run.sh）
  demo/           最小演示（./demo/build.sh；DEMO_AUTO=1 自检）
  xcheck/         Windows / Linux 交叉类型检查（./xcheck/xcheck.sh）
  tools/bake_cjk_font_ofl.py   只接受 OFL 字体的 CJK 位图字库烘焙
```

## 各模块状态

| 模块 | macOS | Windows | Linux / Deck |
|---|---|---|---|
| AppPaths | **实测** | 规则有单测（纯函数），未上机 | 规则有单测，未上机 |
| SafeSave | **实测**（含模拟崩溃） | 未上机；底层 `File.Move` = `MoveFileExW(REPLACE_EXISTING)` | 未上机；底层 `rename` + fsync |
| Settings / KeyRebind / Loc | **实测**（平台无关） | 同左（纯 Zan） | 同左 |
| Display 全屏切换 | **实测**：`toggleFullScreen:` 进/出原生全屏（styleMask 12→16396→12） | **未实测**：无边框铺满 + `ChangeDisplaySettingsExA` 独占 | **未实测**：`_NET_WM_STATE_FULLSCREEN` |
| Display 显示器/分辨率枚举 | **实测**（CoreGraphics，运行期加载） | **未实测**（EnumDisplayDevicesA / EnumDisplaySettingsA） | **未实测**，只报当前 X screen 尺寸 |
| vsync 开关 | 不可控 | 不可控 | 不可控 |
| FrameLimiter | **实测**（60fps×30 帧 = 502–504ms） | 纯 Zan，未上机 | 纯 Zan，未上机 |
| 字体烘焙脚本 | 授权检查**实测**；烘焙需要 Pillow（本机没装，没跑） | — | — |

"未实测"的代码都通过了交叉目标的类型检查和代码生成（`./xcheck/xcheck.sh`：win-x64 / linux-x64 生成 LLVM IR）。
完整的 win-x64 交叉编译目前在**引擎内部**报错（`Zan.Gui/.../Win32Shell.Present.zan` 的 `AtomicInt.NativeExchange`），ddz 也一样，跟本目录无关。

---

## 游戏接入（以 ddz 为例：build.sh 改 1 处，main.zan 加 12 行；已用 ddz 副本实测编译通过）

**1. build.sh**：在 zanc 参数里加上 `../common/platform/src`（只加 `src`，不要加整个 `platform`，否则会把 demo/tests 的 `Main` 一起编进去）：

```bash
"$ZAN_HOME/build/zanc" client/src ../common/kit ../common/platform/src --auto-stdlib ...
```

**2. 主循环**（`using Platform;`）：

```csharp
Settings settings; FrameLimiter limiter;

public void Start(GuiHost host) {
    AppPaths.Init("你的工作室", "斗地主");                    // 决定用户数据目录
    settings = new Settings(AppPaths.SettingsFile());
    settings.DefaultBinding("pass", Vk.Letter("p"));        // 登记默认键位（可选）
    settings.Load();                                        // 缺失/损坏 → 默认值或 .bak
    settings.ApplyInput(host.Input());
    Display.Apply(host, settings);                          // 窗口 / 无边框全屏
    limiter = new FrameLimiter(settings.fpsCap);
    ...
}
public void Update(GuiHost host, int dt) {
    limiter.Wait();
    Display.Update(host);
    ...
}
public void Event(GuiHost host, int kind, int code) {
    if (kind == 4 && code == Vk.F11) { settings.windowMode = Display.Toggle(host); settings.Save(); }
    ...
}
```

**3. 存档**改用 `SafeSave`（取代 `Kit.Store` / `GameSaveStore`）：

```csharp
SafeSave.Write(AppPaths.SaveFile("slot1"), json, 3);   // 版本 3，带 CRC32
SaveData d = SafeSave.Read(AppPaths.SaveFile("slot1"));
if (d.ok) { if (d.version < 3) { /* 迁移 */ } Load(d.payload); }
```

> `common/kit/Store.zan` 写的是 `~/.<app>/`（macOS 不在 Application Support）且不是原子写，我们这边不能改它。
> 需要 kit 维护方决定：要么 Store 内部改用 `Platform.SafeSave` + `AppPaths`，要么游戏逐个换成 SafeSave。

---

## API

### AppPaths
| 调用 | 说明 |
|---|---|
| `Init(studio, game)` | 启动时调一次。名字里的 `/ \ : * ? " < > \|` 会被替换成 `_` |
| `Root()` | 根目录（首次调用时创建）。Windows `%APPDATA%\<Studio>\<Game>`；macOS `~/Library/Application Support/<Game>`；Linux `$XDG_DATA_HOME/<Game>` 或 `~/.local/share/<Game>`（相对路径的 XDG 值按规范忽略） |
| `Saves()` / `Logs()` / `Cache()` / `Dir(name)` | 子目录（自动创建） |
| `File(name)` / `SettingsFile()` / `SaveFile(slot)` | 文件路径（`saves/<slot>.sav`） |
| `Compute(os, appdata, home, xdg, studio, game)` | 纯函数，三平台规则可单测 |
| 环境变量 `ZAN_DATA_DIR` | 整体覆盖根目录（测试、便携版、排障） |

Steam Auto-Cloud 可直接配这几个目录（Windows `%APPDATA%/<Studio>/<Game>/saves`，macOS `~/Library/Application Support/<Game>/saves`，Linux `~/.local/share/<Game>/saves`）。

### SafeSave
写入流程：写 `<path>.tmp` → fsync → 旧正式档**校验通过才**复制成 `.bak.tmp` → fsync → Move 成 `.bak` → **直接 `Move(tmp, path)` 覆盖**（不先 Delete）。任何一步崩溃，磁盘上都有一份完整的旧档或新档。

| 调用 | 说明 |
|---|---|
| `Write(path, payload, version[, withChecksum=true])` | 信封格式：首行 `ZSAVE 1 v=<版本> crc=<crc32> len=<字节数>`，后接正文 |
| `Read(path)` → `SaveData` | 依次试 正式档 → `.bak` → `.tmp`（tmp 必须带校验和）；`ok / payload / version / source / recovered / error` |
| `Parse(text)` | 单独校验一份信封文本 |
| `WriteText(path, text)` / `ReadText(path, validator)` | 无信封的原子写（给可手改的 JSON 用）；validator 不通过时退到 `.bak` |
| `Delete(path)` / `Exists(path)` | 连同 `.bak` / `.tmp` |
| `Checksum.Crc32(s)` / `Crc32Hex(s)` | CRC-32（zlib 同款），按 UTF-8 字节计算 |

### Settings
JSON（可手改），原子写 + `.bak`。字段：`windowMode width height monitor vsync fpsCap`、`master music sfx voice muted`（0..1）、`language`、按键绑定（键名存成 `"Space"`、`"A"`、`"F1"` 等）、`Get/Set/GetInt/SetInt` 自定义键值。

| 调用 | 说明 |
|---|---|
| `new Settings(path)` → `DefaultBinding(action, k1[, k2])` → `Load()` | 先登记默认键位再读盘；`fresh` = 没文件，`recovered` = 用了 `.bak` |
| `Save()` | |
| `ApplyAudio(AudioBus)` / `CaptureAudio(AudioBus)` | 四路音量 + 静音 ↔ `Game.Foundation.AudioBus` |
| `MusicGain() / SfxGain() / VoiceGain()` | master×分路（静音为 0），给不用 AudioBus 的游戏（`Kit.Sfx`） |
| `ApplyInput(InputMap)` | 用设置里的绑定**替换** InputMap 中这些动作的按键，其他动作不动 |
| `Keys(action) / SetKey(action, slot, key) / ResetBinding / ResetBindings / ActionsUsing(key, except)` | |
| 版本迁移 | `CurrentVersion = 2`；`MigrateBuiltin` 演示了 v1 平铺格式 → v2；游戏侧可设 `onMigrate = (JsonValue root) => {...}`（改已有键要用 `root.Set`，`Put` 是追加且首键胜） |
| 越界保护 | 分辨率、fpsCap、音量读入时都会夹到合法范围 |

### KeyRebind
```csharp
KeyRebind rb = new KeyRebind(settings, host.Input());
rb.reserved.Add(Vk.F11);                 // 不允许绑定的键
rb.Begin("jump", 0);                      // 监听：下一个键绑到 jump 的第 0 个槽位
// Event 里：if (kind == 4 && rb.Listening()) { rb.Feed(code); return; }
```
`Feed` 返回 `Bound / Cancelled（Esc）/ Rejected / Unchanged`；`conflicts` 是这次涉及的冲突动作。冲突策略 `policy`：`Swap`（默认，对方换成你的旧键）/ `Steal`（从对方摘掉）/ `Reject` / `Allow`。`AllConflicts()` 做全表检查；`ResetAction / ResetAll` 恢复默认；默认 `autoSave = true`。
键码是 Windows VK 码（三平台驱动统一），常量见 `Vk`；`KeyNames.Id / Parse / Display`（Display 会查语言包里的 `key.<ID>`）。

### Loc（基于 `System.Globalization.Lang`）
| 调用 | 说明 |
|---|---|
| `Init(dirs, code)` / `InitDir(dir, code)` / `SetLanguage(code)` | 语言包 `<dir>/<code>.json` 平铺键值 |
| `T(key)` / `TOr(key, dflt)` | 缺失时记录，并回退 key / dflt |
| `F(key, a0[, a1[, a2]])` / `FList(key, list)` | `{0}{1}` 位置占位 |
| `Fn(key, names, vals)` / `FormatNamed(tpl, …)` | `{name}` 具名占位 |
| `{{` `}}` | 字面花括号；不认识的占位原样保留 |
| `Missing()` / `WriteMissingReport(path)` | 本次运行遇到的缺失键（`{"zh":["k1",…]}`）；`logMissing = true` 时实时打印 |
| `Compare(base, target)` | 静态比对两个包，发版前跑一遍 |

### Display / FrameLimiter
| 调用 | 说明 |
|---|---|
| `SetMode(host, Windowed/Borderless/Exclusive, w, h, monitor)` | 返回实际生效模式。macOS / Linux 不支持独占，会降级为 Borderless |
| `Toggle(host)` | 窗口 ↔ 无边框全屏 |
| `Apply(host, settings)` | 按设置应用 |
| `Update(host)` | **每帧调**：macOS 全屏动画结束后才改窗口尺寸；玩家用系统手势（⌃⌘F）退出全屏时同步状态 |
| `IsFullscreen(host)` / `Mode()` | |
| `Monitors()` / `Modes(monitor)` / `WindowSizes(monitor)` | 显示器、可选分辨率（去重降序）、窗口模式推荐尺寸（16:9，≤显示器 90%） |
| `VsyncControllable()` | 恒为 false，原因见下 |
| `new FrameLimiter(fps)` → 每帧 `Wait()` | 按理想时间线推进；粗 sleep 到截止前 2ms，剩下的自旋补齐；落后超过一帧就重置。`lastFrameMs` 是实测帧间隔 |

**各平台实现**
- **macOS**：`objc_msgSend`（`[DllImport("objc")]`）调 `NSWindow toggleFullScreen:`，先给窗口加 `NSWindowCollectionBehaviorFullScreenPrimary`。Gui 的窗口是无边框 NSWindow，`window.handle` 就是 `NSWindow*`。枚举用 CoreGraphics / CoreFoundation，**运行期 `Interop.Load` 加委托调用**：`[DllImport]` 的库名会被当成 `-l` 传给链接器，框架名链接不上；而且只在 Gui 驱动被拉进来时才碰巧可解析。所有调用都是标量参数，不传结构体，arm64 / x64 ABI 一致。
  - 没有独占全屏（macOS 普通 App 不该切分辨率）。`monitor` 参数被忽略，全屏会进入窗口当前所在的显示器。
- **Windows（未实测）**：`user32`。保存窗口样式和位置 → 去掉 `WS_CAPTION | WS_THICKFRAME`，加 `WS_POPUP` → `SetWindowPos` 铺满目标显示器。独占全屏先 `ChangeDisplaySettingsExA(CDS_FULLSCREEN)`，失败就降级为无边框；回窗口模式时 `ChangeDisplaySettingsA(NULL)` 恢复桌面分辨率。DEVMODEA / DISPLAY_DEVICEA / MONITORINFO 都按 x64 偏移手工布局。
- **Linux（未实测）**：运行期加载 `libX11.so.6`，单独开一个 Display 连接，向根窗口发 `_NET_WM_STATE` ClientMessage（与引擎自己做最大化的方式相同）。不用 XRandR 改分辨率，独占降级为无边框；显示器枚举只返回当前 X screen。

**vsync**：Zan 宿主每帧都按显示器刷新出帧（`RequestAnimationFrame` / `TakeDisplayFrame`），驱动里把交换间隔固定成 0、自己掐节拍，游戏侧没有开关。所以 `Settings.vsync` 只记录玩家偏好，"关 vsync" 的效果无法实现。上限可以用 FrameLimiter 设（只在低于刷新率时生效，例如 60Hz 屏限 30）。

---

## 字体授权（审计 §5）

`tools/bake_cjk_font_ofl.py` 由 `zan-lang/scripts/bake_cjk_font.py` 改造而来（原件未动），输出格式不变（`cjk_font.png` + `cjk_font.txt`），另外生成 `cjk_font.LICENSE.txt`（字体名、版本、版权、授权、SHA-256），用于第三方许可清单。

- **必须**用 `--font` 或 `ZAN_CJK_FONT` 指定字体，不再自动使用系统字体。
- 读字体的 name 表：nameID 13/14 必须声明 SIL Open Font License，否则需要 `--license-file OFL.txt`。
- 黑名单：微软雅黑 / 宋体 / 黑体 / 苹方 / Hiragino / 华文 / Arial Unicode 等；版权方含 Microsoft / Apple / Monotype / 方正 / 汉仪等的字体；操作系统字体目录下的文件。命中任一项都拒绝，带了 OFL.txt 也一样。
- `--check` 只查授权，不需要 Pillow。烘焙需要 Pillow（`python3 -m pip install pillow`）。
- `--extra-chars` / `--extra-file`：补运行期才出现的字（玩家改名、Steam 昵称），建议补常用 3500 字。

```bash
python3 tools/bake_cjk_font_ofl.py --font assets/fonts/NotoSansSC-Regular.otf \
    --license-file assets/fonts/OFL.txt OUT_DIR src/*.zan assets/lang/*.json
```

本机现状：系统里没有独立安装的 OFL 中文字体。唯一找到的是 Shadowrocket.app 内置的 `NotoSansSC-Regular.ttf`（Noto Sans SC 本身是 OFL）。但它的 name 表没有许可字段，族名显示为 "Noto Sans SC Thin"，可能是可变字体，Pillow 默认会渲染成细体。商业发行应使用官方发布的静态字重文件，并附上 OFL.txt，**需要你提供**。推荐 Noto Sans SC 或思源黑体 Regular/Medium 的 `.otf` 加 `OFL.txt`；要手写风格可以用霞鹜文楷 `LXGWWenKai-Regular.ttf`。

---

## 测试与验证

```bash
./tests/run.sh               # 无头：AppPaths/SafeSave（含模拟崩溃）/Settings（含迁移、损坏回退）/KeyRebind/Loc/枚举/限帧，当前 105 项全过
./xcheck/xcheck.sh           # win-x64 / linux-x64 类型检查 + 代码生成
./demo/build.sh && DEMO_AUTO=1 ./build/platform-demo   # 真窗口：存档、进出全屏、改键、30fps 上限、设置重载
./demo/build.sh && ./build/platform-demo               # 手动：F11 / R / 1 2 3 / M / L / Esc
```

## 已知坑（Zan 侧，写给其他会话）
- 顶层类名不能叫 `T`：它会遮蔽 Zan.Gui 里泛型参数 `T`，导致 `ControlChildren does not implement GetEnumerator` 这种莫名其妙的报错。
- `new List<string>(dict.Keys)` 只得到 1 个元素；要用 `foreach`。
- `JsonValue.Put` 是追加且"首键胜"，对已有键无效，要用 `Set`。
- 屏幕锁定或窗口不可见时，GuiHost 会卡在 `WaitEvent`，任何窗口程序都不会推进。自动化测试要在解锁状态下跑。
