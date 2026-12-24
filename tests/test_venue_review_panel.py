import re
import shlex
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1] / "skills/venue-review-panel/SKILL.md"


class VenueReviewPanelTests(unittest.TestCase):
    def test_grok_review_command_disables_web_without_blanket_approval(self):
        skill = SKILL.read_text(encoding="utf-8")
        grok = skill.split("- **Grok.**", 1)[1].split("\n\n", 1)[0]
        commands = re.findall(r"`(--prompt-file [^`]+)`", grok)
        self.assertTrue(commands)
        for command in commands:
            args = shlex.split(re.sub(r"<[^>]+>", "value", command))
            self.assertIn("--disable-web-search", args)
            self.assertNotIn("--always-approve", args)
            self.assertEqual(args[args.index("--output-format") + 1], "json")
