#!/usr/bin/env python3
"""多语言工具箱（纯标准库，无第三方依赖）。约定见 common/platform/README.md「游戏接入多语言」。

子命令（也可以用同目录下的 loc-extract / loc-check / loc-pseudo / loc-fonts 包装脚本）：

  extract  SRC... [--pack lang/zh-Hans.json] [--out loc-candidates.tsv] [--write-pack]
      扫描 .zan 源码：
        * 已接入的调用 Loc.TOr("键","中文") / Loc.T("键") / Tr.T("键","中文") / Tr.F(...) / Tx.T(...)
          → 收集 键→中文（--write-pack 时合并进 zh-Hans.json，同键不同中文报冲突）；
        * 其余写死的中文字面量 → 候选清单（TSV）：位置、类别、建议键、原文、建议替换写法。
          类别：plain（可直接替换）/ concat（与变量拼接，应改成带 {0} 的模板）/ log（日志，通常不翻译）。
          建议键 = 已有同文键（复用）或 <文件名>.<文本哈希>，多次运行稳定。
  check    [LANG_DIR=lang] [--base zh-Hans] [--langs zh-Hant,en,...|all] [--max-ratio 1.8] [--strict] [--json]
      对比每个语言包与 base：缺键、多余键、占位符不一致（{0}/{name}）、空译文、
      非 CJK 语言里残留汉字、JSON 错误 / 重复键 → 错误（退出码 1）；
      超长（显示宽度比 > max-ratio，CJK 字计 2）→ 警告（--strict 时也算错误）。
  pseudo   [LANG_DIR=lang] [--from en|zh-Hans] [--out LANG_DIR/qps.json] [--expand 0.4]
      生成伪本地化包 qps：加重音、加长 40%、方括号包裹，占位符与转义原样保留。
      运行游戏时 ZAN_LANG=qps（Platform.Loc）或 KIT_LANG=qps（kit Tr）即可。
  import-add SRC_FILE... [--lang-dir lang]
      迁移旧写法：把源码里的 Add("键", "中文", "English") 表合并进 lang/zh-Hans.json 与 lang/en.json。
  fonts    --font FILE[#index] [--font ...] [--atlas cjk_font.txt] LANG_FILE...
      报告每个语言包里字体（多个 --font 视为回退链）没有字形的字符；有缺字退出码 1。

退出码：0 通过；1 有错误；2 用法错误。
"""
import argparse
import glob
import hashlib
import json
import os
import re
import struct
import sys
import unicodedata

SUPPORTED = ["zh-Hans", "zh-Hant", "en", "ja", "ko", "ru", "de", "fr", "es", "pt-BR"]
CJK_LANGS = {"zh-Hans", "zh-Hant", "ja"}           # 允许出现汉字的语言
DEFAULT_CALLS = ["Loc.TOr", "Loc.T", "Loc.F", "Loc.Fn", "Tr.T", "Tr.F", "Tx.T"]
LOG_HINTS = ("Console.Write", "Log(", "Log.", ".Log", "Debug.", "Trace", "Assert", "throw ", "Exception(")


# ============================================================ 通用

def is_han(ch):
    cp = ord(ch)
    return 0x3400 <= cp <= 0x9FFF or 0xF900 <= cp <= 0xFAFF or 0x20000 <= cp <= 0x2FFFF


def has_cjk(s):
    for ch in s:
        cp = ord(ch)
        if is_han(ch) or 0x3040 <= cp <= 0x30FF or 0x3000 <= cp <= 0x303F or 0xFF00 <= cp <= 0xFFEF or 0xAC00 <= cp <= 0xD7AF:
            return True
    return False


def vwidth(s):
    """显示宽度：东亚宽字符记 2，其余记 1（占位符按其字面长度）。"""
    w = 0
    for ch in s:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


PH_RE = re.compile(r"\{\{|\}\}|\{([A-Za-z0-9_]+)\}")


def placeholders(s):
    out = []
    for m in PH_RE.finditer(s):
        if m.group(1) is not None:
            out.append(m.group(1))
    return sorted(out)


def load_pack(path):
    """返回 (dict, errors)。检测 JSON 错误、重复键、非字符串值。"""
    errs = []
    dups = []

    def hook(pairs):
        d = {}
        for k, v in pairs:
            if k in d:
                dups.append(k)
            d[k] = v
        return d
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=hook)
    except (OSError, ValueError) as e:
        return None, [f"无法解析：{e}"]
    if not isinstance(data, dict):
        return None, ["顶层必须是对象 {\"键\": \"译文\"}"]
    for k in dups:
        errs.append(f"重复键：{k}")
    for k, v in data.items():
        if not isinstance(v, str):
            errs.append(f"值不是字符串：{k}")
    return {k: v for k, v in data.items() if isinstance(v, str)}, errs


def dump_pack(path, d):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")


# ============================================================ extract

def zan_unescape(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            out.append({"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "0": "\0"}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def zan_escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")


def tokenize_strings(text):
    """返回 [(start, end, raw_inner, line)]：所有 "..." 字面量（跳过 // 与 /* */ 注释、'x' 字符字面量）。
    $"..." 内插字符串也收（标记为 interp）。"""
    res = []
    i, n, line = 0, len(text), 1
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            seg = text[i:(n if j < 0 else j + 2)]
            line += seg.count("\n")
            i = n if j < 0 else j + 2
        elif c == "'":
            j = i + 1
            while j < n and text[j] != "'":
                j += 2 if text[j] == "\\" else 1
            i = j + 1
        elif c == '"':
            interp = i > 0 and text[i - 1] == "$"
            j = i + 1
            while j < n and text[j] != '"':
                if text[j] == "\n":
                    break
                j += 2 if text[j] == "\\" else 1
            res.append((i, j + 1, text[i + 1:j], line, interp))
            i = j + 1
        else:
            i += 1
    return res


def call_before(text, start, calls):
    """字面量前面紧挨着的是不是 CALL( 或 CALL("键", ；返回 (call, argIndex) 或 (None, -1)。"""
    k = start - 1
    while k >= 0 and text[k] in " \t\r\n":
        k -= 1
    if k < 0:
        return None, -1
    if text[k] == "(":
        head = text[max(0, k - 40):k].rstrip()
        for c in calls:
            if head.endswith(c):
                return c, 0
        return None, -1
    if text[k] == ",":
        # 往前找到上一个字面量和它前面的 CALL(
        m = re.search(r'([A-Za-z_][A-Za-z0-9_.]*)\(\s*"((?:[^"\\\n]|\\.)*)"\s*$', text[max(0, k - 300):k])
        if m and m.group(1) in calls:
            return m.group(1), 1
    return None, -1


def suggest_key(stem, text, reverse):
    if text in reverse:
        return reverse[text]
    h = hashlib.sha1(text.encode("utf-8")).hexdigest()[:6]
    return f"{stem}.t{h}"


def cmd_extract(a):
    calls = a.calls.split(",") if a.calls else DEFAULT_CALLS
    pack = {}
    if a.pack and os.path.exists(a.pack):
        pack, errs = load_pack(a.pack)
        pack = pack or {}
    reverse = {}
    for k, v in pack.items():
        reverse.setdefault(v, k)
    files = []
    for s in a.src:
        if os.path.isdir(s):
            files += sorted(glob.glob(os.path.join(s, "**", "*.zan"), recursive=True))
        elif s.endswith(".zan"):
            files.append(s)
    keyed, conflicts, cands = {}, [], []
    for path in files:
        if os.path.basename(path) == "LangData.zan":
            continue
        text = open(path, encoding="utf-8").read()
        lines = text.split("\n")
        stem = re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(os.path.basename(path))[0]).strip("_").lower() or "text"
        toks = tokenize_strings(text)
        for idx, (st, en, raw, line, interp) in enumerate(toks):
            call, arg = call_before(text, st, calls)
            val = zan_unescape(raw)
            if call and arg == 1:
                key = zan_unescape(toks[idx - 1][2]) if idx > 0 else ""
                if key:
                    if key in keyed and keyed[key][0] != val:
                        conflicts.append((key, keyed[key][0], val, f"{path}:{line}"))
                    keyed.setdefault(key, (val, f"{path}:{line}"))
                continue
            if call and arg == 0 and not has_cjk(val):
                continue            # 键本身
            if not has_cjk(val):
                continue
            src_line = lines[line - 1] if line - 1 < len(lines) else ""
            before = text[max(0, st - 3):st].rstrip()
            after = text[en:en + 3].lstrip()
            if any(h in src_line for h in LOG_HINTS):
                kind = "log"
            elif interp or before.endswith("+") or after.startswith("+"):
                kind = "concat"
            else:
                kind = "plain"
            key = suggest_key(stem, val, reverse)
            reverse.setdefault(val, key)
            repl = f'Loc.TOr("{key}", "{zan_escape(val)}")' if kind == "plain" else f'Loc.F("{key}", ...)  // 模板化：{zan_escape(val)}…{{0}}'
            cands.append((f"{path}:{line}", kind, key, val, repl))
    # 输出
    out = a.out or "loc-candidates.tsv"
    with open(out, "w", encoding="utf-8") as f:
        f.write("location\tkind\tsuggested_key\ttext\treplacement\n")
        for c in cands:
            f.write("\t".join(x.replace("\t", " ").replace("\n", "\\n") for x in c) + "\n")
    by_kind = {}
    for c in cands:
        by_kind[c[1]] = by_kind.get(c[1], 0) + 1
    print(f"扫描 {len(files)} 个文件：已接入 {len(keyed)} 个键；写死的中文 {len(cands)} 处 "
          f"(plain {by_kind.get('plain', 0)} / concat {by_kind.get('concat', 0)} / log {by_kind.get('log', 0)}) → {out}")
    per_file = {}
    for c in cands:
        if c[1] != "log":
            f = c[0].rsplit(":", 1)[0]
            per_file[f] = per_file.get(f, 0) + 1
    for f, n in sorted(per_file.items(), key=lambda x: -x[1])[:15]:
        print(f"  {n:5d}  {f}")
    for k, v1, v2, where in conflicts:
        print(f"  冲突 {k}: \"{v1}\" vs \"{v2}\" ({where})")
    if a.write_pack:
        pack_path = a.pack or "lang/zh-Hans.json"
        os.makedirs(os.path.dirname(pack_path) or ".", exist_ok=True)
        merged = dict(pack)
        added = 0
        for k, (v, _) in keyed.items():
            if k not in merged:
                added += 1
            merged[k] = v
        if a.include_candidates:
            for c in cands:
                if c[1] == "plain" and c[2] not in merged:
                    merged[c[2]] = c[3]
                    added += 1
        dump_pack(pack_path, dict(sorted(merged.items())))
        print(f"{pack_path}: {len(merged)} 键（新增 {added}）")
    return 1 if conflicts else 0


# ============================================================ check

def cmd_check(a):
    d = a.lang_dir
    base_path = os.path.join(d, a.base + ".json")
    if not os.path.exists(base_path):
        print(f"错误：找不到源语言包 {base_path}")
        return 1
    base, errs = load_pack(base_path)
    errors, warnings = [], []
    for e in errs:
        errors.append((a.base, e))
    if base is None:
        for lang, e in errors:
            print(f"[{lang}] {e}")
        return 1
    if a.langs == "all":
        langs = sorted(os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(d, "*.json")))
        langs = [l for l in langs if l != a.base and l != "qps" and not l.endswith(".candidates")]
    else:
        langs = [l for l in (a.langs.split(",") if a.langs else SUPPORTED) if l != a.base]
    report = {}
    for lang in langs:
        p = os.path.join(d, lang + ".json")
        r = {"missing": [], "extra": [], "placeholder": [], "empty": [], "han": [], "long": [], "errors": []}
        report[lang] = r
        if not os.path.exists(p):
            r["errors"].append("语言包文件不存在")
            continue
        pack, perr = load_pack(p)
        r["errors"] += perr
        if pack is None:
            continue
        for k, src in base.items():
            if k not in pack:
                r["missing"].append(k)
                continue
            t = pack[k]
            if t.strip() == "" and src.strip() != "":
                r["empty"].append(k)
                continue
            if placeholders(t) != placeholders(src):
                r["placeholder"].append(f"{k}: {placeholders(src)} → {placeholders(t)}")
            if lang not in CJK_LANGS and any(is_han(ch) for ch in PH_RE.sub("", t)):
                r["han"].append(f"{k}: {t}")
            sw, tw = vwidth(PH_RE.sub("", src)), vwidth(PH_RE.sub("", t))
            if sw > 0 and tw > sw * a.max_ratio and tw - sw > a.min_extra:
                r["long"].append(f"{k}: {tw}/{sw}={tw / sw:.2f}")
        for k in pack:
            if k not in base:
                r["extra"].append(k)
    n_err = 0
    for lang, r in report.items():
        errs_here = len(r["errors"]) + len(r["missing"]) + len(r["placeholder"]) + len(r["empty"]) + len(r["han"])
        if not a.allow_extra:
            errs_here += len(r["extra"])
        if a.strict:
            errs_here += len(r["long"])
        n_err += errs_here
        status = "OK " if errs_here == 0 else "ERR"
        print(f"[{status}] {lang:8s} 缺 {len(r['missing']):4d}  多 {len(r['extra']):3d}  占位符 {len(r['placeholder']):3d}  "
              f"空 {len(r['empty']):3d}  残留汉字 {len(r['han']):3d}  超长 {len(r['long']):3d}  {'; '.join(r['errors'])}")
        if not a.quiet:
            for name, label in (("missing", "缺键"), ("extra", "多余键"), ("placeholder", "占位符"), ("empty", "空译文"),
                                ("han", "残留汉字"), ("long", f"超长(>{a.max_ratio}×)")):
                items = r[name]
                for it in items[: a.limit]:
                    print(f"        {label}: {it}")
                if len(items) > a.limit:
                    print(f"        {label}: …另 {len(items) - a.limit} 项")
    print(f"源语言 {a.base}：{len(base)} 键；检查 {len(langs)} 种语言；错误 {n_err}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    return 1 if n_err else 0


# ============================================================ pseudo

ACCENT = dict(zip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
                  "àƀçðéƒĝĥîĵķļɱñöþǫŕšţûṽŵẋýžÀƁÇÐÉƑĜĤÎĴĶĻṀÑÖÞǪŔŠŢÛṼŴẊÝŽ"))
PAD = "~"


def pseudo_one(s, expand):
    out, pos = [], 0
    for m in PH_RE.finditer(s):
        out.append("".join(ACCENT.get(c, c) for c in s[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append("".join(ACCENT.get(c, c) for c in s[pos:]))
    body = "".join(out)
    extra = int(round(vwidth(PH_RE.sub("", s)) * expand))
    return "[" + body + PAD * max(extra, 1 if s else 0) + "]"


def cmd_pseudo(a):
    src = a.src_lang
    if not src:
        src = "en" if os.path.exists(os.path.join(a.lang_dir, "en.json")) else "zh-Hans"
    p = os.path.join(a.lang_dir, src + ".json")
    pack, errs = load_pack(p)
    if pack is None:
        print(f"错误：{p}：{errs}")
        return 1
    base_path = os.path.join(a.lang_dir, "zh-Hans.json")
    base = load_pack(base_path)[0] if os.path.exists(base_path) else pack
    out = {}
    for k in base:   # 以源语言键集为准：en 缺的键用中文伪化，照样能暴露"漏抽"
        out[k] = pseudo_one(pack.get(k, base[k]), a.expand)
    dst = a.out or os.path.join(a.lang_dir, "qps.json")
    dump_pack(dst, out)
    print(f"{dst}: {len(out)} 键（来源 {src}，加长 {int(a.expand * 100)}%）")
    return 0


# ============================================================ fonts

def _font_offset(data, index):
    if data[:4] == b"ttcf":
        n = struct.unpack(">I", data[8:12])[0]
        if index >= n:
            raise ValueError(f"TTC 只有 {n} 个字体")
        return struct.unpack(">I", data[12 + 4 * index:16 + 4 * index])[0]
    return 0


def read_cmap(path, index=0):
    """返回字体支持的码点集合（cmap format 4 / 12 / 13 / 0 / 6）。"""
    data = open(path, "rb").read()
    off = _font_offset(data, index)
    num = struct.unpack(">H", data[off + 4:off + 6])[0]
    cmap = None
    for i in range(num):
        r = off + 12 + i * 16
        if data[r:r + 4] == b"cmap":
            cmap = struct.unpack(">I", data[r + 8:r + 12])[0]
    if cmap is None:
        raise ValueError("没有 cmap 表")
    n_sub = struct.unpack(">H", data[cmap + 2:cmap + 4])[0]
    cps = set()
    for i in range(n_sub):
        pid, eid, so = struct.unpack(">HHI", data[cmap + 4 + i * 8:cmap + 12 + i * 8])
        if not (pid == 0 or (pid == 3 and eid in (1, 10))):
            continue
        t = cmap + so
        fmt = struct.unpack(">H", data[t:t + 2])[0]
        if fmt == 4:
            seg2 = struct.unpack(">H", data[t + 6:t + 8])[0]
            segs = seg2 // 2
            ends = struct.unpack(f">{segs}H", data[t + 14:t + 14 + seg2])
            starts = struct.unpack(f">{segs}H", data[t + 16 + seg2:t + 16 + 2 * seg2])
            deltas = struct.unpack(f">{segs}h", data[t + 16 + 2 * seg2:t + 16 + 3 * seg2])
            ro_pos = t + 16 + 3 * seg2
            ros = struct.unpack(f">{segs}H", data[ro_pos:ro_pos + seg2])
            for s in range(segs):
                for c in range(starts[s], ends[s] + 1):
                    if c == 0xFFFF:
                        continue
                    if ros[s] == 0:
                        g = (c + deltas[s]) & 0xFFFF
                    else:
                        gp = ro_pos + 2 * s + ros[s] + 2 * (c - starts[s])
                        g = struct.unpack(">H", data[gp:gp + 2])[0]
                        if g:
                            g = (g + deltas[s]) & 0xFFFF
                    if g:
                        cps.add(c)
        elif fmt in (12, 13):
            ngroups = struct.unpack(">I", data[t + 12:t + 16])[0]
            for gi in range(ngroups):
                s, e, g = struct.unpack(">III", data[t + 16 + gi * 12:t + 28 + gi * 12])
                if fmt == 13 and g == 0:
                    continue
                cps.update(range(s, e + 1))
        elif fmt == 0:
            ids = data[t + 6:t + 262]
            cps.update(c for c in range(256) if ids[c])
        elif fmt == 6:
            first, cnt = struct.unpack(">HH", data[t + 6:t + 10])
            ids = struct.unpack(f">{cnt}H", data[t + 10:t + 10 + 2 * cnt])
            cps.update(first + i for i in range(cnt) if ids[i])
    return cps


def read_atlas(path):
    lines = open(path, encoding="utf-8").read().split("\n")
    cps = set(int(x) for x in lines[1].split()) if len(lines) > 1 else set()
    cps.update(range(32, 127))   # 位图字库的 ASCII 由 GlyphFont 负责
    return cps


def cmd_fonts(a):
    covered = set()
    names = []
    for f in a.font or []:
        path, _, idx = f.partition("#")
        try:
            covered |= read_cmap(path, int(idx or 0))
        except (OSError, ValueError, struct.error) as e:
            print(f"错误：读不了字体 {f}：{e}")
            return 2
        names.append(os.path.basename(f))
    for f in a.atlas or []:
        covered |= read_atlas(f)
        names.append(os.path.basename(f))
    if not names:
        print("用法：loc.py fonts --font FILE [--font ...] [--atlas cjk_font.txt] LANG_FILE...")
        return 2
    print(f"字体（回退链）：{' → '.join(names)}；共 {len(covered)} 个码点")
    total_missing = 0
    for p in a.packs:
        pack, errs = load_pack(p)
        if pack is None:
            print(f"[ERR] {p}: {errs}")
            total_missing += 1
            continue
        miss = {}
        for k, v in pack.items():
            for ch in PH_RE.sub("", v):
                cp = ord(ch)
                if cp < 32 or ch.isspace() or 0xFE00 <= cp <= 0xFE0F or cp in (0x200B, 0x200C, 0x200D):
                    continue
                if cp not in covered:
                    miss.setdefault(ch, []).append(k)
        total_missing += len(miss)
        tag = "OK " if not miss else "ERR"
        print(f"[{tag}] {os.path.basename(p):16s} 缺字形 {len(miss)} 个")
        for ch, keys in sorted(miss.items(), key=lambda x: -len(x[1]))[: a.limit]:
            print(f"        U+{ord(ch):04X} {ch}  ({len(keys)} 处，如 {keys[0]})")
        if len(miss) > a.limit:
            print(f"        …另 {len(miss) - a.limit} 个：{''.join(sorted(miss)[a.limit:a.limit + 80])}")
    return 1 if total_missing else 0


# ============================================================ import-add

ADD_RE = re.compile(r'\bAdd\(\s*"((?:[^"\\\n]|\\.)*)"\s*,\s*"((?:[^"\\\n]|\\.)*)"\s*,\s*"((?:[^"\\\n]|\\.)*)"\s*\)')


def cmd_import_add(a):
    zh_path = os.path.join(a.lang_dir, "zh-Hans.json")
    en_path = os.path.join(a.lang_dir, "en.json")
    zh = (load_pack(zh_path)[0] or {}) if os.path.exists(zh_path) else {}
    en = (load_pack(en_path)[0] or {}) if os.path.exists(en_path) else {}
    n, conflicts = 0, 0
    for f in a.src:
        text = open(f, encoding="utf-8").read()
        for m in ADD_RE.finditer(text):
            k, z, e = (zan_unescape(x) for x in m.groups())
            if k in zh and zh[k] != z:
                print(f"  冲突 {k}: \"{zh[k]}\" vs \"{z}\" ({f})")
                conflicts += 1
            zh[k] = z
            en[k] = e
            n += 1
    os.makedirs(a.lang_dir, exist_ok=True)
    dump_pack(zh_path, dict(sorted(zh.items())))
    dump_pack(en_path, dict(sorted(en.items())))
    print(f"导入 {n} 条 → {zh_path}（{len(zh)} 键）、{en_path}（{len(en)} 键）")
    return 1 if conflicts else 0


# ============================================================ main

def main(argv=None):
    ap = argparse.ArgumentParser(description="Zan 游戏多语言工具（extract / check / pseudo / fonts）")
    sub = ap.add_subparsers(dest="cmd")
    e = sub.add_parser("extract", help="扫描源码中的中文字符串")
    e.add_argument("src", nargs="+")
    e.add_argument("--pack", default="lang/zh-Hans.json")
    e.add_argument("--out", default="")
    e.add_argument("--calls", default="", help="逗号分隔的本地化调用名，默认 " + ",".join(DEFAULT_CALLS))
    e.add_argument("--write-pack", action="store_true", help="把已接入调用的 键→中文 合并进 --pack")
    e.add_argument("--include-candidates", action="store_true", help="--write-pack 时连 plain 候选也写进去（建议键）")
    c = sub.add_parser("check", help="检查语言包")
    c.add_argument("lang_dir", nargs="?", default="lang")
    c.add_argument("--base", default="zh-Hans")
    c.add_argument("--langs", default="", help="逗号分隔；all = 目录里所有；默认 10 种 Steam 常用语言")
    c.add_argument("--max-ratio", type=float, default=2.5)
    c.add_argument("--min-extra", type=int, default=4, help="超长判定还要求宽度至少多出这么多（过滤短词噪声）")
    c.add_argument("--allow-extra", action="store_true")
    c.add_argument("--strict", action="store_true", help="超长也算错误")
    c.add_argument("--quiet", action="store_true")
    c.add_argument("--limit", type=int, default=20)
    c.add_argument("--json", default="")
    p = sub.add_parser("pseudo", help="生成伪本地化包 qps")
    p.add_argument("lang_dir", nargs="?", default="lang")
    p.add_argument("--from", dest="src_lang", default="")
    p.add_argument("--out", default="")
    p.add_argument("--expand", type=float, default=0.4)
    ia = sub.add_parser("import-add", help="迁移 Add(键, 中文, English) 表")
    ia.add_argument("src", nargs="+")
    ia.add_argument("--lang-dir", default="lang")
    f = sub.add_parser("fonts", help="字体覆盖检查")
    f.add_argument("packs", nargs="+")
    f.add_argument("--font", action="append")
    f.add_argument("--atlas", action="append")
    f.add_argument("--limit", type=int, default=30)
    a = ap.parse_args(argv)
    if a.cmd == "extract":
        return cmd_extract(a)
    if a.cmd == "check":
        return cmd_check(a)
    if a.cmd == "pseudo":
        return cmd_pseudo(a)
    if a.cmd == "import-add":
        return cmd_import_add(a)
    if a.cmd == "fonts":
        return cmd_fonts(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
