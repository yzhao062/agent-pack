"""Regression tests for skills/promo-video/scripts/plan_timing.py (stdlib unittest, Python 3.9+, no network)."""
import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "promo-video" / "scripts" / "plan_timing.py"
spec = importlib.util.spec_from_file_location("plan_timing", SCRIPT)
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)

SCRIPT_SPEC = {
    "fade": 0.5,
    "gap": 0.6,
    "scenes": [
        {"name": "title", "lead": 0.5, "tail": 3.5, "lines": []},
        {"name": "one", "lead": 1.0, "tail": 2.0, "lines": ["Hello there.", {"say": "S Q L reads it.", "text": "SQL reads it."}]},
        {"name": "two", "lead": 0.5, "tail": 3.0, "lines": ["Bye."]},
    ],
}
LENGTHS = {"Hello there.": 2.0, "S Q L reads it.": 3.0, "Bye.": 1.0}


class Plan(unittest.TestCase):
    def setUp(self):
        self.timing, self.narration, self.cues, self.total = pt.plan(SCRIPT_SPEC, LENGTHS.__getitem__)

    def test_silent_scene_lasts_lead_plus_tail(self):
        self.assertEqual(self.timing["title"]["dur"], 4.0)
        self.assertEqual(self.timing["title"]["lines"], [])

    def test_scene_length_has_no_pause_after_its_last_sentence(self):
        # lead 1.0 + 2.0 + gap 0.6 + 3.0 + tail 2.0
        self.assertEqual(self.timing["one"]["dur"], 8.6)
        self.assertEqual([ln["o"] for ln in self.timing["one"]["lines"]], [1.0, 3.6])

    def test_scenes_overlap_by_the_crossfade_except_the_last(self):
        self.assertEqual(self.timing["one"]["start"], 3.5)
        self.assertEqual(self.timing["two"]["start"], 11.6)
        self.assertEqual(self.total, 11.6 + 0.5 + 1.0 + 3.0)

    def test_voice_spelling_stays_out_of_captions(self):
        self.assertEqual(self.narration[1]["text"], "S Q L reads it.")
        self.assertEqual(self.timing["one"]["lines"][1]["text"], "SQL reads it.")
        self.assertEqual(self.cues[1][2], "SQL reads it.")

    def test_narration_lines_carry_scene_and_offset(self):
        self.assertEqual([(n["scene"], n["offset"]) for n in self.narration], [("one", 1.0), ("one", 3.6), ("two", 0.5)])

    def test_cues_sit_on_the_video_clock(self):
        start, end, _ = self.cues[0]
        self.assertAlmostEqual(start, 4.5)
        self.assertAlmostEqual(end, 6.5)

    def test_spoken_words_count_what_the_voice_reads(self):
        lines = SCRIPT_SPEC["scenes"][1]["lines"]
        self.assertEqual([pt.spoken_words(x) for x in lines], [2, 5])  # "S Q L reads it.", not the 3-word caption

    def test_repeated_scene_name_is_rejected_before_measuring(self):
        spec = {"fade": 0.5, "gap": 0.6, "scenes": [{"name": "case", "lead": 1, "tail": 1, "lines": ["A."]},
                                                    {"name": "case", "lead": 1, "tail": 1, "lines": ["B."]}]}
        measured = []
        with self.assertRaises(ValueError) as ctx:
            pt.plan(spec, lambda say: measured.append(say) or 1.0)
        self.assertIn("case", str(ctx.exception))
        self.assertEqual(measured, [])

    def test_srt_time_format(self):
        self.assertEqual(pt.srt_time(3723.456), "01:02:03,456")
        self.assertEqual(pt.srt_time(59.9996), "00:01:00,000")


if __name__ == "__main__":
    unittest.main()
