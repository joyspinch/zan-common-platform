#!/usr/bin/env python3
"""烘焙 CJK 位图字库（商业发行版）——只接受 SIL OFL 授权字体。

改自 zan-lang/scripts/bake_cjk_font.py（原件不动）。输出格式完全相同，可直接替换：
    OUT_DIR/cjk_font.png   白字透明底图集
    OUT_DIR/cjk_font.txt   "cell cols scale count" + 升序码点
另外多写一份 OUT_DIR/cjk_font.LICENSE.txt：字体名、版本、版权、授权声明、SHA-256，
用于发行包的第三方许可清单（OFL 要求随字体/衍生物附带版权与许可声明）。

与原脚本的区别：
  * 不再自动在系统里找字体（原脚本默认微软雅黑 msyh.ttc，商业发行不能用）；
    必须用 --font 或环境变量 ZAN_CJK_FONT 明确指定。
  * 读字体 name 表（nameID 13 许可描述 / 14 许可 URL / 0 版权），必须声明 SIL Open Font License；
    否则拒绝。字体没写许可字段时可用 --license-file 指向随字体分发的 OFL.txt。
  * 黑名单：微软雅黑/宋体/黑体、苹方、冠冕/Hiragino、华文、Arial Unicode 等系统商业字体，
    以及版权方为 Microsoft / Apple / Monotype / 方正 / 汉仪 等的字体，一律拒绝（即使带了 OFL.txt）。
  * 码点来源可以是任意 UTF-8 文本（.zan 源码、语言包 .json），另可 --extra-chars / --extra-file 补字
    （玩家改名等运行期输入，建议补常用 3500 字）。
  * --check 只做授权检查，不需要 Pillow。

用法：
    python3 bake_cjk_font_ofl.py --font NotoSansSC-Regular.otf OUT_DIR src/*.zan assets/lang/*.json
    python3 bake_cjk_font_ofl.py --check --font SomeFont.ttf
推荐 OFL 中文字体：Noto Sans SC / Noto Sans CJK（= 思源黑体 Source Han Sans）、Noto Serif SC（思源宋体）、
霞鹜文楷 LXGW WenKai、站酷系列（ZCOOL KuaiLe / QingKe HuangYou / XiaoWei）、得意黑 Smiley Sans。
"""
import argparse
import hashlib
import os
import struct
import sys

CELL = 54        # 设计单元（与原脚本一致）
SCALE = 3        # 图集按 CELL*SCALE 像素烘焙
COLS = 32

DENY_FILE_TOKENS = [
    "msyh", "msjh", "simsun", "simhei", "simkai", "simfang", "nsimsun", "mingliu", "dengxian", "deng.",
    "yugoth", "yumin", "meiryo", "msgothic", "msmincho", "malgun", "batang", "gulim",
    "pingfang", "hiragino", "stheiti", "stsong", "stkaiti", "stfangsong", "songti", "heiti", "kaiti",
    "lantinghei", "hannotate", "hanzipen", "wawati", "xingkai", "yuanti", "libian", "weibei", "baoli",
    "applegothic", "applesdgothic", "arialuni", "arial unicode", "fzlt",
]
DENY_OWNER_TOKENS = [
    "microsoft", "apple inc", "apple computer", "monotype", "founder", "方正", "hanyi", "汉仪",
    "dynacomware", "华康", "changzhou sinotype", "华文", "iwata", "morisawa", "fontworks", "sandoll", "yoon",
]
DENY_DIRS = ["/system/library/fonts", "/system/library/assetsv2", "c:/windows/fonts", "c:\\windows\\fonts"]
OFL_MARKERS = ["sil open font license", "open font license", "scripts.sil.org/ofl", "openfontlicense.org", "ofl-1.1", "ofl 1.1"]


# ---------------------------------------------------------------- name 表（纯 Python）

def _read_name_table(path):
    """返回 {nameID: [str,...]}（只取第一个字体；TTC/OTC 取第 0 个）。"""
    with open(path, "rb") as f:
        data = f.read()
    off = 0
    if data[:4] == b"ttcf":
        off = struct.unpack(">I", data[12:16])[0]
    num_tables = struct.unpack(">H", data[off + 4:off + 6])[0]
    name_off = None
    for i in range(num_tables):
        rec = off + 12 + i * 16
        tag = data[rec:rec + 4]
        if tag == b"name":
            name_off = struct.unpack(">I", data[rec + 8:rec + 12])[0]
            break
    if name_off is None:
        return {}
    _, count, str_off = struct.unpack(">HHH", data[name_off:name_off + 6])
    out = {}
    for i in range(count):
        r = name_off + 6 + i * 12
        pid, eid, lid, nid, ln, so = struct.unpack(">HHHHHH", data[r:r + 12])
        raw = data[name_off + str_off + so:name_off + str_off + so + ln]
        if pid == 3 or pid == 0:
            try:
                s = raw.decode("utf-16-be")
            except UnicodeDecodeError:
                continue
        elif pid == 1:
            s = raw.decode("latin-1")
        else:
            continue
        out.setdefault(nid, [])
        if s not in out[nid]:
            out[nid].append(s)
    return out


def check_license(font_path, license_file=None):
    """返回 (ok, info_dict, reason)。"""
    info = {"path": os.path.abspath(font_path)}
    low_path = info["path"].lower().replace("\\", "/")
    base = os.path.basename(low_path)
    for tok in DENY_FILE_TOKENS:
        if tok in base:
            return False, info, f"文件名命中商业/系统字体黑名单（{tok}）"
    for d in DENY_DIRS:
        if low_path.startswith(d):
            return False, info, f"字体位于操作系统字体目录 {d}：系统字体随系统授权，不能烘焙进游戏发行"
    try:
        names = _read_name_table(font_path)
    except Exception as e:  # noqa: BLE001
        return False, info, f"无法解析字体文件：{e}"
    first = lambda nid: (names.get(nid) or [""])[0]
    info.update(family=first(16) or first(1), full=first(4), version=first(5), copyright=first(0),
                manufacturer=first(8), license=first(13), license_url=first(14))
    owner_text = " ".join(names.get(0, []) + names.get(7, []) + names.get(8, [])).lower()
    family_text = " ".join(names.get(1, []) + names.get(4, []) + names.get(16, [])).lower()
    for tok in DENY_OWNER_TOKENS:
        if tok in owner_text:
            return False, info, f"版权/厂商为商业字体方（{tok}）"
    for tok in ("microsoft yahei", "simsun", "pingfang", "hiragino", "arial unicode", "heiti", "songti"):
        if tok in family_text:
            return False, info, f"字体族名命中商业字体（{tok}）"
    lic_text = " ".join(names.get(13, []) + names.get(14, [])).lower()
    if any(m in lic_text for m in OFL_MARKERS):
        info["license_source"] = "font name table (nameID 13/14)"
        return True, info, "OFL（字体内声明）"
    if license_file:
        try:
            t = open(license_file, encoding="utf-8", errors="replace").read()
        except OSError as e:
            return False, info, f"读不到 --license-file：{e}"
        if "SIL OPEN FONT LICENSE" in t.upper():
            info["license_source"] = os.path.abspath(license_file)
            info["license"] = info.get("license") or "SIL Open Font License 1.1 (see license file)"
            return True, info, "OFL（随附 OFL.txt）"
        return False, info, "--license-file 不是 SIL OFL 文本"
    return False, info, "字体 name 表没有声明 SIL Open Font License；若确认是 OFL 字体，请用 --license-file 指向随附的 OFL.txt"


# ---------------------------------------------------------------- 烘焙

def collect_codepoints(files, extra):
    cps = set()
    for p in files:
        with open(p, encoding="utf-8") as f:
            for ch in f.read():
                if ord(ch) > 126:
                    cps.add(ord(ch))
    for ch in extra:
        if ord(ch) > 126:
            cps.add(ord(ch))
    return sorted(cps)


def bake(font_path, out_dir, cps):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        sys.exit("需要 Pillow（python3 -m pip install pillow）；--check 模式不需要")
    px = CELL * SCALE
    font = ImageFont.truetype(font_path, int(px * 0.82))
    ascent, descent = font.getmetrics()
    base_y = (px - (ascent + descent)) // 2
    rows = (len(cps) + COLS - 1) // COLS
    img = Image.new("RGBA", (COLS * px, rows * px), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    missing = []
    for i, cp in enumerate(cps):
        cx, cy = (i % COLS) * px, (i // COLS) * px
        ch = chr(cp)
        bbox = d.textbbox((0, 0), ch, font=font)
        w = bbox[2] - bbox[0]
        if w <= 0 and not ch.isspace():
            missing.append(ch)
        d.text((cx + (px - w) // 2 - bbox[0], cy + base_y), ch, font=font, fill=(255, 255, 255, 255))
    img.save(os.path.join(out_dir, "cjk_font.png"))
    with open(os.path.join(out_dir, "cjk_font.txt"), "w") as f:
        f.write(f"{CELL} {COLS} {SCALE} {len(cps)}\n")
        f.write(" ".join(map(str, cps)) + "\n")
    return missing


def write_provenance(out_dir, info, reason):
    h = hashlib.sha256(open(info["path"], "rb").read()).hexdigest()
    lines = [
        "Bitmap glyph atlas cjk_font.png is generated from the font below.",
        "The font is licensed under the SIL Open Font License 1.1; the atlas is distributed under the same terms.",
        "",
        f"Font family : {info.get('family', '')}",
        f"Full name   : {info.get('full', '')}",
        f"Version     : {info.get('version', '')}",
        f"Copyright   : {info.get('copyright', '')}",
        f"Manufacturer: {info.get('manufacturer', '')}",
        f"License     : {info.get('license', '')}",
        f"License URL : {info.get('license_url', '')}",
        f"Checked via : {info.get('license_source', '')} ({reason})",
        f"Source file : {os.path.basename(info['path'])}",
        f"SHA-256     : {h}",
        "",
        "Ship the font's full OFL.txt alongside the game (e.g. licenses/OFL-<font>.txt).",
    ]
    with open(os.path.join(out_dir, "cjk_font.LICENSE.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser(description="Bake CJK bitmap font atlas from an SIL OFL font only.")
    ap.add_argument("--font", default=os.environ.get("ZAN_CJK_FONT", ""), help="OFL 字体文件（或环境变量 ZAN_CJK_FONT）")
    ap.add_argument("--license-file", default="", help="字体 name 表未声明许可时，随字体分发的 OFL.txt")
    ap.add_argument("--check", action="store_true", help="只检查授权，不烘焙")
    ap.add_argument("--extra-chars", default="", help="额外要烘焙的字符")
    ap.add_argument("--extra-file", action="append", default=[], help="额外字表文件（UTF-8，可多次）")
    ap.add_argument("out_dir", nargs="?")
    ap.add_argument("sources", nargs="*")
    a = ap.parse_args()
    if not a.font:
        sys.exit("必须用 --font 或 ZAN_CJK_FONT 指定一个 SIL OFL 授权的中文字体（如 NotoSansSC-Regular.otf / LXGWWenKai-Regular.ttf）。\n"
                 "本脚本不会自动使用系统字体。")
    if not os.path.isfile(a.font):
        sys.exit(f"找不到字体文件：{a.font}")
    ok, info, reason = check_license(a.font, a.license_file or None)
    print(f"[license] {'OK' if ok else 'REJECTED'}: {reason}")
    for k in ("family", "version", "copyright", "license", "license_url"):
        if info.get(k):
            print(f"          {k}: {info[k][:160]}")
    if not ok:
        sys.exit(2)
    if a.check:
        return
    if not a.out_dir or not (a.sources or a.extra_file or a.extra_chars):
        sys.exit("用法：bake_cjk_font_ofl.py --font FONT OUT_DIR SRC [SRC...]")
    cps = collect_codepoints(a.sources + a.extra_file, a.extra_chars)
    if not cps:
        sys.exit("no non-ASCII codepoints found")
    os.makedirs(a.out_dir, exist_ok=True)
    missing = bake(a.font, a.out_dir, cps)
    write_provenance(a.out_dir, info, reason)
    print(f"baked {len(cps)} glyphs -> {a.out_dir}/cjk_font.png (+ cjk_font.LICENSE.txt)")
    if missing:
        print(f"warning: 字体缺 {len(missing)} 个字形：{''.join(missing[:60])}")


if __name__ == "__main__":
    main()
