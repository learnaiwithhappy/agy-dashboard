"""Unit tests for the Smart Rules & Skills Coach (stdlib unittest, no transcripts needed)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import coach  # noqa: E402


def sess(sid, **signals):
    base = {
        "corrections": [], "error_sigs": {}, "max_streak": ("", 0), "themes": [],
        "skills_loaded": [], "ctx_peak": 0, "compacted": False, "top_tools": [],
    }
    base.update(signals)
    return {"id": sid, "title": f"Session {sid}", "credits": 1.0, "coach": {"savings_cr": 0.0}, "signals": base}


SKILLS = [
    {"id": "docker-expert", "source": "Curated CLI", "desc": "Docker & containers"},
    {"id": "systematic-debugging", "source": "Curated CLI", "desc": "Debugging"},
]


def kinds(cards, kind):
    return [c for c in cards if c["kind"] == kind]


class SignalTests(unittest.TestCase):
    def test_correction_detection(self):
        self.assertTrue(coach.is_correction("no, that didn't render in the browser"))
        self.assertTrue(coach.is_correction("that didn't work"))
        self.assertFalse(coach.is_correction("build the dashboard please"))
        self.assertFalse(coach.is_correction("/compact"))
        self.assertEqual(coach.correction_theme("it didn't render, where's the http link?"), "verify-output")

    def test_error_signatures_only_on_shell_output(self):
        shell = "Command exited with code 1.\nCommand output:\nPermissionError: [Errno 13]"
        self.assertEqual(coach.error_signatures(shell), ["sandbox-permission"])  # nonzero-exit suppressed
        self.assertEqual(coach.error_signatures("Showing lines 1-10\nraise PermissionError"), [])

    def test_themes_prompt_vs_command(self):
        self.assertIn("containers", coach.detect_themes("", "podman compose up"))
        self.assertNotIn("debugging", coach.detect_themes("", "grep error log.txt"))
        self.assertIn("debugging", coach.detect_themes("the build is broken", ""))


class PlaybookTests(unittest.TestCase):
    def test_correction_rule_needs_two_sessions(self):
        c = {"text": "didn't render", "theme": "verify-output"}
        cards = coach.build_coach_playbook([sess("a", corrections=[c]), sess("b", corrections=[c])], SKILLS)
        self.assertEqual(len([x for x in kinds(cards, "rule") if x["signal"] == "corrections"]), 1)
        cards = coach.build_coach_playbook([sess("a", corrections=[c, c])], SKILLS)
        self.assertEqual(len([x for x in kinds(cards, "rule") if x["signal"] == "corrections"]), 0)

    def test_error_rule_threshold(self):
        three = [sess("a", error_sigs={"sandbox-permission": 2}), sess("b", error_sigs={"sandbox-permission": 1})]
        self.assertTrue(any(c["id"] == "rule-err-sandbox-permission" for c in coach.build_coach_playbook(three, SKILLS)))
        two = [sess("a", error_sigs={"sandbox-permission": 1}), sess("b", error_sigs={"sandbox-permission": 1})]
        self.assertFalse(any(c["id"] == "rule-err-sandbox-permission" for c in coach.build_coach_playbook(two, SKILLS)))

    def test_underused_vs_new_skill(self):
        ss = [sess(x, themes=["containers"]) for x in "abc"]
        cards = coach.build_coach_playbook(ss, SKILLS)
        self.assertEqual(kinds(cards, "underused_skill")[0]["skill_slug"], "docker-expert")
        self.assertFalse(kinds(cards, "new_skill"))
        cards = coach.build_coach_playbook(ss, [])
        self.assertEqual(len(kinds(cards, "new_skill")), 1)
        self.assertIn("SKILL", kinds(cards, "new_skill")[0]["agy_prompt"])

    def test_loaded_skill_suppresses_suggestion(self):
        ss = [sess(x, themes=["containers"], skills_loaded=["docker-expert"]) for x in "abc"]
        self.assertFalse(kinds(coach.build_coach_playbook(ss, SKILLS), "underused_skill"))

    def test_gemini_md_coverage(self):
        ss = [sess("a", error_sigs={"python-alias": 2}), sess("b", error_sigs={"python-alias": 2})]
        card = next(c for c in coach.build_coach_playbook(ss, SKILLS, "Never use the WindowsApps python alias")
                    if c["id"] == "rule-err-python-alias")
        self.assertTrue(card["already_covered"])
        stats = coach.coach_stats([card])
        self.assertEqual(stats["covered_hidden"], 1)
        self.assertEqual(stats["rules"], 0)

    def test_context_bloat(self):
        ss = [sess("a", ctx_peak=200_000), sess("b", ctx_peak=180_000), sess("c", ctx_peak=300_000, compacted=True)]
        eff = [c for c in coach.build_coach_playbook(ss, SKILLS) if c["id"] == "eff-compact"]
        self.assertEqual(len(eff), 1)
        self.assertEqual(len(eff[0]["evidence"]), 2)

    def test_prompts_and_markdown_have_no_home_paths(self):
        c = {"text": "didn't render", "theme": "verify-output"}
        ss = [sess(x, corrections=[c], error_sigs={"traceback": 3}, themes=["containers"]) for x in "abc"]
        for card in coach.build_coach_playbook(ss, SKILLS):
            for field in ("agy_prompt", "markdown", "why"):
                self.assertNotIn("C:\\Users\\", card[field])
                self.assertNotIn("/home/", card[field])

    def test_session_skill_hints(self):
        hints = coach.session_skill_hints(sess("a", themes=["containers", "debugging"]), SKILLS)
        self.assertEqual([h["slug"] for h in hints], ["docker-expert", "systematic-debugging"])


if __name__ == "__main__":
    unittest.main()
