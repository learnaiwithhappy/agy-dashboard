"""Release-gate unit tests for AGY Dashboard v3.0.0 onboarding, Neon parity, and IIFE snapshot hygiene."""

from __future__ import annotations

import re
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agy_dashboard  # noqa: E402
import collectors  # noqa: E402


class ReleaseV30Tests(unittest.TestCase):
    def test_neon_and_orchestrator_model_label_and_tier_parity(self) -> None:
        self.assertEqual(collectors.pretty_model_name("gemini-4-neon"), "Gemini 4 Neon")
        self.assertEqual(collectors.pretty_model_name("orchestrator-neon"), "Orchestrator (Neon)")
        self.assertEqual(collectors.pretty_model_name("orchestrator-argon"), "Orchestrator (Argon)")
        self.assertEqual(collectors.pretty_model_name("orchestrator-carbon"), "Orchestrator (Carbon)")
        self.assertEqual(collectors.pretty_model_name("gemini-4-hydrogen"), "Gemini 4 Hydrogen")

        self.assertEqual(collectors.map_model_to_tier("Gemini 4 Neon"), "Argon (Pro)")
        self.assertEqual(collectors.map_model_to_tier("Orchestrator (Neon)"), "Argon (Pro)")
        self.assertEqual(collectors.map_model_to_tier("Orchestrator (Argon)"), "Argon (Pro)")
        self.assertEqual(collectors.map_model_to_tier("Orchestrator (Carbon)"), "Carbon (Flash)")
        self.assertEqual(collectors.map_model_to_tier("Gemini 4 Carbon"), "Carbon (Flash)")
        self.assertEqual(collectors.map_model_to_tier("Gemini 4 Hydrogen"), "Hydrogen (Flash-Lite)")
        self.assertEqual(collectors.map_model_to_tier("Claude Sonnet 5.5"), "Claude / GPT Pool")

    def test_v30_snapshot_contains_all_v3_features_and_unique_top_level_functions(self) -> None:
        html = agy_dashboard.render_page(
            {"skills": [], "windows": [], "git_repos": [], "mcp_servers": [], "plugins": []},
            inline=True,
            token="secret-tok",
        )
        self.assertNotIn("secret-tok", html)
        self.assertNotIn("import {", html)
        self.assertNotIn("export function", html)

        for expected in (
            "Welcome to AGY Dashboard v3",
            "replayWelcomeBtn",
            "Recommended for You",
            "Underused Skills Audio Briefing",
            "Manage Repo Scan Folders",
            "Local Commit to Repo",
            "Inspect Tools",
            "Gemini 4 Neon",
        ):
            self.assertIn(expected, html)

        bundled = agy_dashboard._bundle_inline_js()
        fn_names = re.findall(r"(?m)^(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(", bundled)
        counts = Counter(fn_names)
        dups = {name: c for name, c in counts.items() if c > 1}
        self.assertEqual(dups, {}, f"Duplicate top-level functions in snapshot IIFE bundle: {dups}")


if __name__ == "__main__":
    unittest.main()
