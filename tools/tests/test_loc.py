#!/usr/bin/env python3
"""tools/loc.py 的测试：python3 -I tools/tests/test_loc.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LOC = os.path.join(os.path.dirname(HERE), "loc.py")
FIX = os.path.join(HERE, "fixtures")


def run(*args, cwd=None):
    p = subprocess.run([sys.executable, "-I", LOC] + list(args), capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout + p.stderr


class Check(unittest.TestCase):
    def test_reports_all_problem_kinds(self):
        code, out = run("check", os.path.join(FIX, "lang"), "--langs", "en,de,ja,ko,fr", "--max-ratio", "2.5")
        self.assertEqual(code, 1, out)
        self.assertIn("[ERR] de", out)
        self.assertIn("缺键: help.long", out)
        self.assertIn("多余键: extra.key", out)
        self.assertIn("占位符: hud.gold: ['0'] → ['1']", out)
        self.assertIn("占位符: greet: ['name'] → []", out)
        self.assertIn("残留汉字: greet", out)
        self.assertIn("重复键：menu.start", out)
        self.assertIn("空译文: greet", out)
        self.assertIn("无法解析", out)              # ko 尾逗号
        self.assertIn("语言包文件不存在", out)       # fr
        self.assertIn("超长", out)
        self.assertIn("help.long", out.split("[OK ] en")[1].split("\n")[1])  # en 只有超长警告
        self.assertIn("[OK ] en", out)

    def test_clean_pack_passes_and_strict(self):
        code, out = run("check", os.path.join(FIX, "lang"), "--langs", "en")
        self.assertEqual(code, 0, out)
        code, out = run("check", os.path.join(FIX, "lang"), "--langs", "en", "--strict")
        self.assertEqual(code, 1, out)

    def test_json_report(self):
        with tempfile.TemporaryDirectory() as t:
            j = os.path.join(t, "r.json")
            run("check", os.path.join(FIX, "lang"), "--langs", "de", "--json", j)
            r = json.load(open(j, encoding="utf-8"))
            self.assertEqual(r["de"]["missing"], ["help.long"])


class Extract(unittest.TestCase):
    def test_extract(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "lang"))
            shutil.copy(os.path.join(FIX, "lang", "zh-Hans.json"), os.path.join(t, "lang"))
            code, out = run("extract", os.path.join(FIX, "src"), "--out", os.path.join(t, "c.tsv"), "--write-pack", cwd=t)
            self.assertEqual(code, 1, out)              # dup 键冲突
            self.assertIn("冲突 dup", out)
            rows = [l.split("\t") for l in open(os.path.join(t, "c.tsv"), encoding="utf-8").read().strip().split("\n")[1:]]
            texts = {r[3]: r for r in rows}
            self.assertNotIn("注释里的中文不算", "".join(texts))
            self.assertEqual(texts["开始游戏"][1], "plain")
            self.assertEqual(texts["开始游戏"][2], "menu.start")      # 复用已有同文键
            self.assertEqual(texts["金币："][1], "concat")
            self.assertEqual(texts["调试信息"][1], "log")
            self.assertIn('带"引号"的中文', texts)
            self.assertEqual(len(rows), 6)                             # Loc.TOr / Tr.T 里的不算候选；Legacy 的 Add 两条算（默认不认 Add）
            pack = json.load(open(os.path.join(t, "lang", "zh-Hans.json"), encoding="utf-8"))
            self.assertEqual(pack["hud.title"], "标题")                 # Tr.T 收进底本
            self.assertEqual(pack["menu.start"], "开始游戏")
            k = texts["带\"引号\"的中文"][2]
            k2 = None
            code, out = run("extract", os.path.join(FIX, "src"), "--out", os.path.join(t, "c2.tsv"), "--pack", "/nonexistent", cwd=t)
            rows2 = [l.split("\t") for l in open(os.path.join(t, "c2.tsv"), encoding="utf-8").read().strip().split("\n")[1:]]
            k2 = {r[3]: r[2] for r in rows2}["带\"引号\"的中文"]
            self.assertEqual(k, k2)                                    # 建议键稳定
            self.assertTrue(k.startswith("sample.t"))


class ImportAdd(unittest.TestCase):
    def test_import(self):
        with tempfile.TemporaryDirectory() as t:
            code, out = run("import-add", os.path.join(FIX, "src", "Sample.zan"), "--lang-dir", t)
            self.assertEqual(code, 0, out)
            with open(os.path.join(t, "en.json"), encoding="utf-8") as f:
                en = json.load(f)
            with open(os.path.join(t, "zh-Hans.json"), encoding="utf-8") as f:
                zh = json.load(f)
            self.assertEqual(en["pause.title"], "PAUSED")
            self.assertEqual(zh["set.press"], "请按新按键…（Esc 取消）")


class Pseudo(unittest.TestCase):
    def test_pseudo(self):
        with tempfile.TemporaryDirectory() as t:
            for f in ("zh-Hans.json", "en.json"):
                shutil.copy(os.path.join(FIX, "lang", f), t)
            code, out = run("pseudo", t)
            self.assertEqual(code, 0, out)
            q = json.load(open(os.path.join(t, "qps.json"), encoding="utf-8"))
            self.assertEqual(set(q), {"menu.start", "hud.gold", "greet", "help.long"})
            self.assertTrue(q["hud.gold"].startswith("[") and q["hud.gold"].endswith("]"))
            self.assertIn("{0}", q["hud.gold"])
            self.assertIn("{name}", q["greet"])
            self.assertNotIn("Gold", q["hud.gold"])                   # 加了重音
            self.assertGreaterEqual(len(q["help.long"]), int(len("Press the space bar to jump over the obstacles in front of you") * 1.4))
            code, out = run("check", t, "--langs", "qps")
            self.assertEqual(code, 0, out)                             # 占位符保持一致


class Fonts(unittest.TestCase):
    FONT = "/Library/Fonts/Arial Unicode.ttf"
    LATIN = "/System/Library/Fonts/Helvetica.ttc"

    @unittest.skipUnless(os.path.exists(LATIN), "no Helvetica")
    def test_latin_font_misses_cjk(self):
        code, out = run("fonts", "--font", self.LATIN, os.path.join(FIX, "lang", "en.json"), os.path.join(FIX, "lang", "zh-Hans.json"))
        self.assertEqual(code, 1, out)
        self.assertIn("[OK ] en.json", out)
        self.assertIn("[ERR] zh-Hans.json", out)
        self.assertIn("U+5F00 开", out)

    @unittest.skipUnless(os.path.exists(FONT), "no Arial Unicode")
    def test_fallback_chain(self):
        code, out = run("fonts", "--font", self.LATIN, "--font", self.FONT, os.path.join(FIX, "lang", "zh-Hans.json"))
        self.assertEqual(code, 0, out)

    def test_atlas(self):
        with tempfile.TemporaryDirectory() as t:
            a = os.path.join(t, "cjk_font.txt")
            with open(a, "w") as f:
                f.write("54 32 3 3\n" + " ".join(str(ord(c)) for c in "开始游") + "\n")
            code, out = run("fonts", "--atlas", a, os.path.join(FIX, "lang", "zh-Hans.json"))
            self.assertEqual(code, 1)
            self.assertIn("U+620F 戏", out)
            self.assertNotIn("U+5F00", out)


if __name__ == "__main__":
    import warnings
    warnings.simplefilter("ignore", ResourceWarning)
    unittest.main(verbosity=1)
