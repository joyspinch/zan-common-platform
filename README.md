# common/platform —— 游戏共用平台核心层（namespace `Platform`）

所有游戏共用的"商业发行外围"：用户数据目录、原子存档、显示模式、持久化设置、按键重绑定、本地化格式化、OFL 字库烘焙。
**纯游戏侧 Zan 代码**（`[DllImport]` / `Interop.Load` 调系统 API），不改 `zan-lang`，符合 ZCSL 第 2(a) 条的规避建议（见 `../../ZAN-COMMERCIAL-AUDIT.md` §9）。

```
common/platform/
  src/            ← 游戏只引这个目录
    AppPaths.zan  SafeSave.zan  Checksum.zan
    Settings.zan  KeyRebind.zan  Keys.zan  Loc.zan  TextFit.zan
    Display.zan  DisplayTypes.zan  DisplayMac.zan  DisplayWin.zan  DisplayX11.zan  FrameLimiter.zan
  tests/          无头测试（./tests/run.sh）
  demo/           最小演示（./demo/build.sh；DEMO_AUTO=1 自检）
  xcheck/         Windows / Linux 交叉类型检查（./xcheck/xcheck.sh）
  tools/loc.py + loc-extract / loc-check / loc-pseudo / loc-fonts   多语言工具（tools/tests/test_loc.py）
  tools/bake_cjk_font_ofl.py   只接受 OFL 字体的 CJK 位图字库烘焙
```

> **游戏接入多语言** 见下文 [多语言：游戏接入](#多语言游戏接入)。

## 各模块状态

| 模块 | macOS | Windows | Linux / Deck |
|---|---|---|---|
| AppPaths | **实测** | 规则有单测（纯函数），未上机 | 规则有单测，未上机 |
| SafeSave | **实测**（含模拟崩溃） | 未上机；底层 `File.Move` = `MoveFileExW(REPLACE_EXISTING)` | 未上机；底层 `rename` + fsync |
| Settings / KeyRebind / Loc / TextFit | **实测**（平台无关） | 同左（纯 Zan） | 同左 |
| 系统语言检测 | **实测**（`NSLocale preferredLanguages` → `zh-Hans-US`） | **未实测**（`GetUserDefaultLocaleName`） | 读 `LANGUAGE/LC_ALL/LC_MESSAGES/LANG`，规则有单测 |
| Display 全屏切换 | **实测**（2026-12 引擎）：引擎原生 `Window.ToggleFullScreen()`；`DEMO_AUTO=1` 真窗口确认客户区 == 显示器 1920×1080、退出回原尺寸、连切 3 次、动画中连按两次 F11 都正确 | **未实测**：无边框铺满 + `ChangeDisplaySettingsExA` 独占（引擎的 ToggleFullScreen 在 Win 上只是最大化，不用） | X11 **未实测**：`_NET_WM_STATE_FULLSCREEN`；Wayland **未实测**：引擎原生 xdg fullscreen |
| Display 显示器/分辨率枚举 | **实测**（CoreGraphics，运行期加载） | **未实测**（EnumDisplayDevicesA / EnumDisplaySettingsA） | **未实测**，只报当前 X screen 尺寸 |
| vsync 开关 | 不可控 | 不可控 | 不可控 |
| FrameLimiter | **实测**真窗口 30 / 60 / 120 / 不限 → 33.3 / 16.7 / 8.3 / 16.7 ms；无头 sleep 模式 60fps×30 帧 = 500ms | 走宿主 `SetMaxFps`（纯 Zan），未上机 | 同左，未上机 |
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

### Loc / TextFit
见 [多语言：游戏接入](#多语言游戏接入)。

### Display / FrameLimiter
| 调用 | 说明 |
|---|---|
| `SetMode(host, Windowed/Borderless/Exclusive, w, h, monitor)` | 返回实际生效模式。macOS / Linux 不支持独占，会降级为 Borderless |
| `Toggle(host)` | 窗口 ↔ 无边框全屏 |
| `Apply(host, settings)` | 按设置应用 |
| `Update(host)` | **每帧调**：原生全屏请求没到位就重发（见下）；退出完成后才改窗口尺寸；玩家用绿灯 / ⌃⌘F 切换时同步状态；把宿主交给 FrameLimiter |
| `IsFullscreen(host)` / `Mode()` | 原生状态 / 本模块记录的模式。mac 上进全屏时 `IsFullscreen` 会比客户区铺满早一两帧变 true |
| `FillsMonitor(host, monitor)` / `Pending()` | 客户区是否已铺满显示器（-1 = 任意一块）/ 还有没到位的切换。"真的全屏了" = `IsFullscreen && FillsMonitor && !Pending` |
| `ClientWidth/ClientHeight/DpiScale(host)`、`NativeFullscreen()`、`NativeToggles()` | 客户区设备像素与缩放；本平台是否走引擎原生全屏；已发出的原生切换次数（诊断用） |
| `Monitors()` / `Modes(monitor)` / `WindowSizes(monitor)` | 显示器、可选分辨率（去重降序）、窗口模式推荐尺寸（16:9，≤显示器 90%） |
| `VsyncControllable()` | 恒为 false，原因见下 |
| `new FrameLimiter(fps)` → 每帧 `Wait()`；改上限 `SetTarget(fps)` | 有宿主时（`Display.Apply/SetMode/Update` 调过即自动绑定，或 `Attach(host)`）**不睡**，把上限交给 `GuiHost.SetMaxFps`；不限（0）时设成显示器刷新率。没有宿主时（无头）按理想时间线 sleep + 自旋。`lastFrameMs` 是实测帧间隔，`FrameLimiter.HostPaced()` 看当前走哪条路 |

**各平台实现**
- **macOS**：调引擎原生 `host.App().window.ToggleFullScreen()` / `IsFullScreen()`（就是 `NSWindow toggleFullScreen:` 和 styleMask 的全屏位；新引擎的窗口是带自绘标题栏的普通 NSWindow，默认就能进全屏空间，不用再改 collectionBehavior）。本模块不再自己发 objc 消息切全屏；`ObjC` 类只剩 Loc 查 `NSLocale`。显示器枚举仍用 CoreGraphics / CoreFoundation，**运行期 `Interop.Load` 加委托调用**（`[DllImport]` 的库名会被当成 `-l` 传给链接器，框架名链接不上）。
  - **切换是异步的，而且会被系统丢掉**：AppKit 在全屏切换动画里（进入后客户区 ~20ms 就铺满，但动画还要再跑 0.3–1 秒）收到的 `toggleFullScreen:` 会被直接丢弃，或者先把 styleMask 翻过去再中止翻回来。旧实现只发一次，所以"进全屏后马上退出"会永远退不出。现在 `Display` 记住想要的状态：原生状态不对就每 500ms 重发（动画中重发会被忽略，不会来回翻），到位后保持 600ms 才算完成，6 秒还不到位就放弃、以原生状态为准。
  - 没有独占全屏（macOS 普通 App 不该切分辨率）。`monitor` 参数被忽略，全屏会进入窗口当前所在的显示器。
- **Linux Wayland（未实测）**：引擎的 Wayland 后端（`WAYLAND_DISPLAY` 非空时自动选用）有真全屏，直接调 `ToggleFullScreen()`。但引擎的 Wayland `IsFullScreen` 没实现（恒 false），所以状态按本模块记录的模式，不做重发。
- **Windows（未实测）**：`user32`。保存窗口样式和位置 → 去掉 `WS_CAPTION | WS_THICKFRAME`，加 `WS_POPUP` → `SetWindowPos` 铺满目标显示器。独占全屏先 `ChangeDisplaySettingsExA(CDS_FULLSCREEN)`，失败就降级为无边框；回窗口模式时 `ChangeDisplaySettingsA(NULL)` 恢复桌面分辨率。DEVMODEA / DISPLAY_DEVICEA / MONITORINFO 都按 x64 偏移手工布局。
- **Linux X11（未实测）**：引擎的 `ToggleFullScreen` 在 X11 上只是最大化，所以仍用自己的实现：运行期加载 `libX11.so.6`，单独开一个 Display 连接，向根窗口发 `_NET_WM_STATE` ClientMessage（与引擎自己做最大化的方式相同）。不用 XRandR 改分辨率，独占降级为无边框；显示器枚举只返回当前 X screen。

**vsync**：Zan 宿主不限帧时按显示器刷新出帧：每帧末尾向显示链路预约下一帧（`RequestDisplayFrame`），同时给自己定一个 **100ms 的保底超时**。游戏侧没有交换间隔开关，`Settings.vsync` 只记录玩家偏好。

**为什么以前限帧多睡约 70ms**（2026-12 引擎，本机实测）：显示链路回调在这台机器上根本不来（显示器醒着、1920×1080@60），连一个什么都不做的空程序都是 101ms/帧，每帧都在等那 100ms 保底超时。FrameLimiter 在 Update 里 sleep 只会更慢（30fps 上限 → 101–106ms）。宿主自带的 `GuiHost.SetMaxFps` 走另一条路：按自己的计时器节拍出帧，不依赖显示链路，实测 30/60/120 → 33.32/16.66/8.33ms。所以 FrameLimiter 现在有宿主时只负责调 `SetMaxFps`，"不限"也设成刷新率。上限可以高于刷新率（120 在 60Hz 屏上就是 8.3ms 出一帧）。

---

## 多语言：游戏接入

### 约定

| 代码 | 母语名（`Loc.NativeName`） | 代码 | 母语名 |
|---|---|---|---|
| `zh-Hans` | 简体中文（**源语言**） | `ru` | Русский |
| `zh-Hant` | 繁體中文 | `de` | Deutsch |
| `en` | English | `fr` | Français |
| `ja` | 日本語 | `es` | Español |
| `ko` | 한국어 | `pt-BR` | Português (Brasil) |

- **文件**：每个游戏 `lang/<code>.json`，平铺 `{"键": "译文"}`，UTF-8（有没有 BOM 都行）。键用 `模块.含义`（`menu.start`、`relic.fireball.desc`）。`lang/zh-Hans.json` 是完整底本，翻译以它为准。
- **占位符**：`{0}{1}…` 或 `{name}`，各语言集合必须一致（loc-check 会查）；`{{` `}}` 表示字面花括号；换行写 `\n`。**不要拼接句子**，语序因语言而异，改用模板。
- **随包分发**：build.sh 的 zanc 参数加 `--embed lang=lang`，语言包会烤进可执行文件（加密存放），三平台一致。运行期 `File` / `Lang` 先读内嵌副本，与工作目录无关（已实测从任意目录启动都能读到）。
  - `tools/release/package-mac.sh` **不会**复制游戏目录下的 `lang/`：它只放 exe、dylib，以及 `--resources/--extra` 显式给的东西。改成内嵌后**不需要改 tools/release**，也不要用 `--resources lang`：那样会进 `Contents/Resources/lang`，而 Loc 找的是相对路径 `lang/`，找不到。Linux / Windows 打包同理。
  - 内嵌副本优先于盘上的同名文件。译者想不重新编译就热测，用 `ZAN_LANG_DIR=/绝对路径/lang`：这个目录排在内嵌的 `lang` 前面。
- **查找顺序**：当前语言 → `en` → `zh-Hans` → 代码里的中文缺省值（`TOr` 的第二个参数；`T` 是键本身）。
  - 有两处偏离"当前 → en → zh-Hans"：中文变体（`zh-Hant`、旧代码 `zh`）先回退 `zh-Hans` 再 `en`，繁体用户看简体比看英文好；源语言 `zh-Hans` 只查自己，缺键直接用代码里的中文，不会掉到英文。
- **首次启动**：`settings.language` 为空时按系统语言自动选，选中的语言必须有包，否则 → en → zh-Hans。
  - macOS 用 `NSLocale preferredLanguages`（实测 `zh-Hans-US` → zh-Hans）；Windows 用 `GetUserDefaultLocaleName`（未实测）；Linux 读 `LANGUAGE / LC_ALL / LC_MESSAGES / LANG`。
  - 映射规则：`zh-TW/HK/MO/Hant` → zh-Hant，其余 `zh*` → zh-Hans，`pt*` → pt-BR，其他按主语言子标签；不支持的语言（如 it）→ en。
  - 设置里可改。也可以用 `Loc.FromSteam(Steam 语言名)` 优先跟随 Steam 客户端语言（`schinese/tchinese/koreana/brazilian/latam…`）。
- **测试开关**：`ZAN_LANG=<code>` 强制语言，不写回设置；`ZAN_LANG=qps` 是伪本地化。

### 接入步骤（每个游戏）

1. **build.sh**：zanc 参数里加 `--embed lang=lang`（`../common/platform/src` 已经在了）。
2. **启动**：把各自的旧方案（`Tr.Install` / `Tx.Init` / `LangPacks.En` / 往 `Lang.packs` 塞字典）换成：
   ```csharp
   Loc.InitGame(settings);   // 读 lang/（内嵌）+ 按设置或系统语言选定
   settings.Save();          // 首次启动把自动选出的语言存下来
   ```
   - zhafantian / xiuxian：`python3 -I ../common/platform/tools/loc.py import-add src/view/Strings.zan`，把 `Add("键","中文","English")` 表转成 `lang/zh-Hans.json` + `lang/en.json`，然后删掉 Strings.zan 里的表。原来的语言代码 `"zh"` 改成 `"zh-Hans"`，已存的设置在读设置之后做一次 `if (s.language == "zh") s.language = "zh-Hans";`。
   - survivors：把 `LangPacks.En` 的内容存成 `lang/en.json`，删掉写缓存目录那段；`Tx.T(key, zh)` 可以保留（它就是 `Loc.TOr`）。
   - wuxia-tactics：从零开始，按第 3 步做。
3. **抽字符串**：
   ```bash
   python3 -I ../common/platform/tools/loc.py extract src --out loc-candidates.tsv
   ```
   扫出所有写死的中文。TSV 每行有位置、类别、建议键、原文和建议写法：
   - `plain`：直接改成 `Loc.TOr("键", "中文")`。
   - `concat`：和变量拼接的，改成模板 `Loc.FOr("hud.gold", "金币：{0}", n)`。
   - `log`：日志，通常不翻译。

   建议键是 `<文件名>.t<哈希>`，重复跑结果不变；同一段原文已在底本里的，会复用那个键。可以改成有意义的键名。
   改完跑 `extract src --write-pack`，把代码里所有 `Loc.TOr/T/F/FOr`、`Tr.T/F`、`Tx.T` 的 `键→中文` 合并进 `lang/zh-Hans.json`；同键不同中文会报冲突，退出码 1。
   - 数据表里的动态键（`Loc.TOr("relic." + id + ".name", r.name)`）扫描抓不到，需要在 `zh-Hans.json` 里手工维护。
4. **翻译**：复制 `zh-Hans.json` 为其他 9 种语言逐条翻译，保留占位符。每款游戏维护 `lang/GLOSSARY.md`，统一专有名词的译法。
5. **设置界面的"语言"项**：
   ```csharp
   string next = Loc.Next(Loc.Language(), +1);    // 只在有包的语言之间循环（Loc.Available()）
   settings.language = next; Loc.SetLanguage(next); settings.Save();
   label = Loc.NativeName(Loc.Language());        // 日本語 / Русский …（语言名永远用母语，不翻译）
   ```
6. **版面**：外文通常比中文宽 1.5–2.5 倍。按钮、标签、段落一律用 `TextFit`：
   ```csharp
   FitResult r = TextFit.Fit(text, boxW, boxH, 22, 14, G.Measure);   // kit 游戏传 G.Measure；非 kit 用 TextFit.CanvasMeasure
   for (int i = 0; i < r.lines.Count; i++) G.Text(x, y + i * r.lineHeight, r.lines[i], col, r.size, false);
   ```
   处理顺序：
   1. 先按宽度换行。中日文按字断；西文、俄文、韩文按空格断；遵守避头尾（`，。！？）」` 不放行首，`（「` 不放行尾）。
   2. 放不下就按比例缩小字号，最小到 `minSize`。
   3. 还放不下就截断，末尾加 `…`（`r.truncated`）。

   单词只在缩到最小字号时才会被按字母硬断。只限宽不限高时传 `boxH = 0`。
7. **字体**：
   - **系统字体路线**（Canvas 的 CPU 后端）：本机实测 ja / ko / ru / de 渲染正常（demo 截图）。
   - **位图图集路线**（survivors 的 `cjk_font`）：图集必须包含所有语言包里的字：
     ```bash
     tools/bake_cjk_font_ofl.py --font <OFL 字体> --license-file OFL.txt OUT src/*.zan lang/*.json
     ```
     然后用 `loc-fonts --atlas OUT/cjk_font.txt lang/*.json` 确认没有缺字。
   - **拿到 OFL 字体之后**：Noto Sans CJK 或思源黑体（同一套字形，覆盖中日韩，含谚文、拉丁、西里尔）建议放 `<游戏>/assets/fonts/`，附 `OFL.txt`，然后：
     ```bash
     tools/loc-fonts --font assets/fonts/NotoSansCJKsc-Regular.otf lang/*.json   # 每种语言报告缺字形，有缺字退出码 1
     ```
     多个 `--font` 视为回退链，`.ttc` 用 `文件#序号`。
   - **注意**：中文字体不一定带全西文。本机 `Hiragino Sans GB` 就缺 `ä É ç õ`，德、法、葡语会出方框；韩文要另配 `AppleSDGothicNeo`。所以换字体后每种语言都要跑一遍。
8. **检查**：test.sh 里加一行：
   ```bash
   python3 -I ../common/platform/tools/loc.py check lang --quiet   # 缺键/多余键/占位符/空译文/残留汉字 → 退出码 1；超长只警告（--strict 也算错）
   ```
   超长的判定：显示宽度比超过 `--max-ratio`（默认 2.5，CJK 字计 2）且至少多 4 个宽度单位。`--langs all` 检查目录里全部语言；`--json r.json` 输出机器可读结果。
9. **伪本地化**：找版面溢出、漏抽的字符串，不需要懂外语。
   ```bash
   python3 -I ../common/platform/tools/loc.py pseudo lang --out /tmp/qps/qps.json   # 不要把 qps 放进 lang/ 发出去
   ZAN_LANG_DIR=/tmp/qps ZAN_LANG=qps ./build/<game>                            # 不用重新编译
   ```
   伪本地化包的样子是 `[Ðîšþļàý ɱöðé: {0}~~~~~~]`：带重音、加长 40%、方括号包裹。
   - 看到**没有方括号的文字**：说明是写死、没走 Loc 的字符串。
   - 看到**右括号被截掉**：说明这个位置会溢出。
10. **运行期缺键**：`Loc.WriteMissingReport(Path.Combine(AppPaths.Logs(), "loc-missing.json"))` 在退出时写出本次遇到的缺键。截图巡演时每种语言跑一遍，这份报告必须为空。

> **与 `common/kit/Tr.zan` + `tools/lang.py` 的关系**：那是 18 款 kit 小游戏在用的另一套运行时（构建时生成 `LangData.zan`）。两套的文件格式完全相同，都是 `lang/<code>.json`、zh-Hans 源、`{0}` 占位，所以 `loc-check / loc-pseudo / loc-fonts` 对 kit 游戏的 `lang/` 同样适用。四款商业游戏统一用本节的 `Platform.Loc`。

### 工具一览（`tools/`，纯 Python 标准库，跑 `python3 -I tools/tests/test_loc.py` 自测）

| 命令 | 作用 | 退出码 |
|---|---|---|
| `loc-extract SRC… [--write-pack] [--include-candidates] [--calls …]` | 扫描写死的中文 → TSV 候选清单；把已接入调用合并进底本 | 同键不同中文 → 1 |
| `loc-check [lang] [--langs …\|all] [--max-ratio 2.5] [--strict] [--json f]` | 每种语言对比 zh-Hans | 有错误 → 1 |
| `loc-pseudo [lang] [--from en] [--out f] [--expand 0.4]` | 生成 qps 伪本地化包 | |
| `loc-fonts --font F [--font F2] [--atlas cjk_font.txt] lang/*.json` | 字体或图集缺字形报告 | 有缺字 → 1 |
| `loc.py import-add FILE… [--lang-dir lang]` | 迁移 `Add(键, 中文, English)` 表 | 冲突 → 1 |

### 运行时 API（`Platform.Loc` / `Platform.TextFit`）
- `Loc.InitGame(settings)` / `Init(dirs, code)` / `InitDir(dir, code)` / `SetLanguage(code)` / `Language()` / `Chain()`
- `T(key)` / `TOr(key, 中文)` / `F(key, a0[,a1[,a2]])` / `FOr(key, 中文模板, a0[,a1[,a2]])` / `FList` / `Fn(key, names, vals)` / `Format` / `FormatNamed`
- `Available()` / `Next(code, ±1)` / `NativeName(code)` / `Supported`（可改，例如对齐 kit 的 16 种）/ `FromSteam(name)`
- `SystemLanguage()` / `Match(tag, available)` / `Choose(settings)`
- `Has(key)` / `Missing()` / `WriteMissingReport(path)` / `Compare(a, b)`；设 `logMissing = true` 会实时打印缺键
- `TextFit.Fit(text, maxW, maxH, size, minSize, measure)` / `FitEx(…, ellipsis)` / `Layout` / `Wrap` / `CanvasMeasure`；`FitResult { lines, size, lineHeight, width, height, fits, truncated, brokeWord }`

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
./tests/run.sh               # 无头：AppPaths/SafeSave（含模拟崩溃）/Settings（含迁移、损坏回退）/KeyRebind/Loc（回退链、系统语言）/TextFit/枚举/限帧（sleep 模式），当前 143 项全过
python3 -I tools/tests/test_loc.py   # 多语言工具 9 项
./xcheck/xcheck.sh           # win-x64 / linux-x64 类型检查 + 代码生成
./demo/build.sh && DEMO_AUTO=1 ./build/platform-demo   # 真窗口：存档、真全屏（客户区==显示器）、进全屏后立刻退出回原尺寸、连切 3 次、退到 1024×576、动画中连按两次 F11、30/60/120/不限 帧率、改键、设置重载
DEMO_START_FS=1 DEMO_AUTO=1 ./build/platform-demo      # 同上，另测"设置里存的是全屏、启动时窗口还没显示就进全屏"
# 真窗口测试：屏幕须解锁、显示器醒着（caffeinate -u -d -t 120 &）；在空目录里跑，避免加载工作目录里别人的 libzan_gui.dylib；
# 新引擎 zanc 不再自动加 -L build/，必要时 export ZAN_LIB_PATH=$ZAN_HOME/build
ZAN_LANG=ja DEMO_SHOT=/tmp/ja.bmp ./build/platform-demo  # 指定语言截图
./demo/build.sh && ./build/platform-demo               # 手动：F11 / R / 1 2 3 / M / L / Esc
```

## 被外部依赖、签名冻结的 API
`common/kit`（18 款 kit 游戏）直接调用以下接口：改名、删除或改签名都会弄坏它们的构建。
- `Display.SetMode` / `Toggle` / `Update` / `IsFullscreen` / `Display.Borderless`
- `Loc.SystemLanguage()` / `Loc.Match(string, List<string>)`
- `TextFit.Fit(...)`

改 `src/` 时先在副本里编译通过再落地，例如：`cp -R src build/stage/src`，改完后 `zanc tests build/stage/src …`，通过了再拷回 `src/`。所有游戏都在实时编译这个目录。

## 已知坑（Zan 侧，写给其他会话）
- 顶层类名不能叫 `T`：它会遮蔽 Zan.Gui 里泛型参数 `T`，导致 `ControlChildren does not implement GetEnumerator` 这种莫名其妙的报错。
- `new List<string>(dict.Keys)` 只得到 1 个元素；要用 `foreach`。
- `JsonValue.Put` 是追加且"首键胜"，对已有键无效，要用 `Set`。
- 屏幕锁定或窗口不可见时，GuiHost 会卡在 `WaitEvent`，任何窗口程序都不会推进。自动化测试要在解锁状态下跑。
- （2026-12 引擎）新增的 `Gui.GuiHost` 与 `Game.Foundation.Gui.GuiHost` 重名：同时 `using Gui;` 和用到 `GuiHost` 的文件会报 E1019 ambiguous，写全名 `Game.Foundation.Gui.GuiHost`（本目录的新代码都写全名）。
- （2026-12 引擎）宿主不限帧时依赖显示链路回调，回调不来就每帧等满 100ms。要稳定帧率就设 `GuiHost.SetMaxFps`（FrameLimiter 已自动做）；**不要在 Update 里 `Thread.Sleep` 限帧**。
- （2026-12 引擎）macOS 全屏切换动画里的 `toggleFullScreen:` 会被丢弃；自己调 `window.ToggleFullScreen()` 的代码要检查结果并重发（`Display` 已处理）。
