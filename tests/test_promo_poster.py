"""Regression tests for skills/promo-poster/scripts/render_check.py (stdlib unittest, Python 3.9+, no network).

The browser layout tests run only where Playwright and its Chromium are installed.
"""
import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "promo-poster" / "scripts" / "render_check.py"
spec = importlib.util.spec_from_file_location("render_check", SCRIPT)
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)


class Matching(unittest.TestCase):
    def test_chinese_line_matches_across_a_line_break(self):
        self.assertTrue(rc.present("欢迎提交你的研究成果。", "年度研讨会现已开放，欢迎\n提交你的研究成果。"))

    def test_japanese_and_korean_lines_match_across_a_line_break(self):
        self.assertTrue(rc.present("こんにちは世界", "こんに\nちは世界"))
        self.assertTrue(rc.present("수학포스터", "수\n학포스터"))

    def test_a_line_break_beside_a_quote_or_latin_word_matches(self):
        self.assertTrue(rc.present("请阅读\u201c使用说明\u201d并提交Python代码",
                                   "请阅读\n\u201c使用说明\u201d\n并提交\nPython代码"))
        self.assertFalse(rc.present("Python", "Pyt\nhon"))

    def test_an_inserted_space_never_matches(self):
        self.assertFalse(rc.present("数学", "数 学"))
        self.assertFalse(rc.present("中A", "中 A"))

    def test_words_must_keep_their_space(self):
        self.assertFalse(rc.present("Open AI", "Built with OpenAI models"))
        self.assertFalse(rc.present("Apply Today", "ApplyToday"))

    def test_a_space_matches_a_line_break(self):
        self.assertTrue(rc.present("Apply at example.org", "Apply at\nexample.org"))

    def test_a_short_word_does_not_match_inside_a_longer_one(self):
        self.assertFalse(rc.present("Cat", "Catalogue"))
        self.assertTrue(rc.present("Cat", "The Cat sat."))

    def test_latin_word_next_to_chinese_still_matches(self):
        self.assertTrue(rc.present("agent", "和agent一起"))


class OptionalLines(unittest.TestCase):
    OPTIONAL = [("Quote", "Ask the question first."), ("Attribution", "A. Writer, 1900")]

    def test_all_present_passes_without_a_choice(self):
        page = "Ask the question first.\nA. Writer, 1900"
        self.assertTrue(rc.optional_state(self.OPTIONAL, page, None)[0])

    def test_absent_lines_need_the_designers_choice(self):
        self.assertFalse(rc.optional_state(self.OPTIONAL, "Apply now", None)[0])
        self.assertTrue(rc.optional_state(self.OPTIONAL, "Apply now", "omitted")[0])

    def test_omitted_fails_when_a_line_is_still_there(self):
        self.assertFalse(rc.optional_state(self.OPTIONAL, "A. Writer, 1900", "omitted")[0])

    def test_included_fails_on_an_altered_sole_line(self):
        self.assertFalse(rc.optional_state([("CTA", "Apply now")], "Apply later", "included")[0])

    def test_repeated_labels_are_checked_line_by_line(self):
        bullets = [("Bullet", "One"), ("Bullet", "Two")]
        self.assertFalse(rc.optional_state(bullets, "One", None)[0])
        self.assertFalse(rc.optional_state(bullets, "One", "included")[0])

    def test_an_absent_optional_line_does_not_fail_a_required_one(self):
        self.assertTrue(rc.present("Applications open Monday", "Applications open Monday"))
        self.assertTrue(rc.optional_state([("Extra", "Applications open Friday")], "Applications open Monday", "omitted")[0])


class CopyFile(unittest.TestCase):
    def test_a_labeled_line_under_a_misspelled_heading_is_reported(self):
        _, optional, problems = rc.parse_copy("## Required Text\n[A] a\n## Optonal Text\n[Date] Friday at noon")
        self.assertEqual(optional, [])
        self.assertEqual(len(problems), 1)
        self.assertIn("line 4", problems[0])

    def test_sections_labels_and_malformed_lines(self):
        text = "\n".join([
            "# Poster Text",
            "intro prose outside a section is ignored",
            "## Required Text",
            "<!-- a note",
            "spanning lines -->",
            "[Headline] Can an agent help?",
            "Missing label line",
            "",
            "## Optional Text",
            "[Quote] Q",
        ])
        required, optional, problems = rc.parse_copy(text)
        self.assertEqual(required, [("Headline", "Can an agent help?")])
        self.assertEqual(optional, [("Quote", "Q")])
        self.assertEqual(len(problems), 1)
        self.assertIn("line 7", problems[0])


def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    try:
        p = sync_playwright().start()
        return p, p.chromium.launch()
    except Exception:
        return None


class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        found = _browser()
        if found is None:
            raise unittest.SkipTest("Playwright with Chromium is not installed")
        cls.pw, cls.browser = found
        cls.page = cls.browser.new_page(viewport={"width": 200, "height": 150})

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def probe(self, html):
        self.page.set_content("<body style='margin:0;font:16px sans-serif'>" + html + "</body>")
        return self.page.evaluate(rc.PAGE_PROBE, [200, 150])

    def test_text_overflowing_its_box_past_the_canvas_is_outside(self):
        out = self.probe('<div style="position:absolute;left:180px;width:15px;white-space:nowrap">Outside canvas</div>')
        self.assertTrue(out["outside"])

    def test_visible_text_in_a_wide_box_is_not_flagged(self):
        out = self.probe('<div style="width:400px">OK</div>')
        self.assertFalse(out["outside"])
        self.assertFalse(out["clipped"])

    def test_text_clipped_by_a_scroll_box_or_a_wrapper_is_clipped(self):
        self.assertTrue(self.probe('<div style="width:6px;overflow:auto;white-space:nowrap">Clipped</div>')["clipped"])
        wrapper = ('<div style="width:60px;height:20px;overflow:hidden">'
                   '<div style="width:100%;height:100%;white-space:nowrap">A long headline here</div></div>')
        self.assertTrue(self.probe(wrapper)["clipped"])

    def test_clipping_follows_a_css_scale_on_the_clipping_box(self):
        box = '<div style="width:50px;overflow:hidden;white-space:nowrap;font:10px monospace;transform:scale({});transform-origin:0 0">{}</div>'
        self.assertFalse(self.probe(box.format(2, "abcdef"))["clipped"])
        self.assertTrue(self.probe(box.format(0.5, "abcdefghijkl"))["clipped"])

    def test_body_overflow_hidden_in_standards_mode_is_not_clipping(self):
        self.page.set_content('<!DOCTYPE html><html><body style="margin:0;overflow:hidden">'
                              '<div style="position:absolute;left:10px;bottom:20px">Footer</div></body></html>')
        self.assertFalse(self.page.evaluate(rc.PAGE_PROBE, [200, 150])["clipped"])

    def test_an_absolute_footer_escapes_a_static_clipping_wrapper(self):
        html = ('<div style="position:relative;width:200px;height:150px">'
                '<div style="overflow:hidden;height:40px">Top line'
                '<div style="position:absolute;left:10px;bottom:10px">Footer</div></div></div>')
        self.assertFalse(self.probe(html)["clipped"])

    def test_a_fixed_footer_inside_a_transformed_clipping_box_is_clipped(self):
        html = ('<div style="transform:translateZ(0);overflow:hidden;width:200px;height:100px">Top'
                '<div style="position:fixed;left:10px;top:120px">Footer</div></div>')
        self.assertTrue(self.probe(html)["clipped"])
        self.assertFalse(self.probe('<div style="overflow:hidden;height:40px">Top'
                                    '<div style="position:fixed;left:10px;top:100px">Footer</div></div>')["clipped"])

    def test_text_directly_in_body_is_measured(self):
        out = self.probe('<span style="font-size:30px">Big</span>tiny')
        self.assertEqual(out["smallest"]["el"], "body")


if __name__ == "__main__":
    unittest.main()
