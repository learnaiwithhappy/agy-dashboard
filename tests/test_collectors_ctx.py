"""Unit tests for active_ctx selection, /compact CHECKPOINT tracking, and skill category overrides."""

from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collectors  # noqa: E402


def _iso(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_transcript(brain_dir: Path, conv_id: str, events: list[dict], mtime_offset_sec: float = 0.0) -> Path:
    assert len(conv_id) == 36
    tp = brain_dir / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    tp.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(ev) for ev in events]
    tp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    now_ts = datetime.datetime.now(datetime.timezone.utc).timestamp() + mtime_offset_sec
    os.utime(tp, (now_ts, now_ts))
    return tp


class ActiveContextAndCompactTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.brain = Path(self._tmp.name) / "brain"
        self.brain.mkdir(parents=True, exist_ok=True)
        self.now = datetime.datetime.now(datetime.timezone.utc)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _collect(self) -> dict:
        with mock.patch.object(collectors, "BRAIN_DIR", self.brain):
            return collectors.collect_transcript_telemetry()

    def test_a_normal_growth(self) -> None:
        cid = "11111111-1111-1111-1111-111111111111"
        _write_transcript(self.brain, cid, [
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(minutes=5)), "content": "<USER_REQUEST>hello world</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(minutes=4)), "model": "Gemini 4 Carbon", "input_tokens": 12000, "cache_read_tokens": 30000, "output_tokens": 500, "content": "hi"},
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(minutes=3)), "content": "<USER_REQUEST>next step</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(minutes=2)), "model": "Gemini 4 Carbon", "input_tokens": 15000, "cache_read_tokens": 45000, "output_tokens": 600, "content": "done"},
        ])
        telem = self._collect()
        ctx = telem["active_ctx"]
        self.assertIsNotNone(ctx)
        self.assertEqual(ctx["session_id"], "11111111")
        self.assertEqual(ctx["state"], "measured")
        self.assertEqual(ctx["context_tokens"], 60000)
        self.assertEqual(ctx["compactions_count"], 0)
        self.assertIsNone(ctx["last_compaction"])

    def test_b_compact_then_no_turn_yet_is_compacted_pending(self) -> None:
        cid = "22222222-2222-2222-2222-222222222222"
        compact_dt = self.now - datetime.timedelta(minutes=1)
        _write_transcript(self.brain, cid, [
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(minutes=10)), "content": "<USER_REQUEST>big build</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(minutes=5)), "model": "Gemini 4 Carbon", "input_tokens": 50000, "cache_read_tokens": 150000, "output_tokens": 1200, "content": "working"},
            {"type": "USER_INPUT", "created_at": _iso(compact_dt), "content": "<USER_REQUEST>/compact</USER_REQUEST>"},
            {"type": "CHECKPOINT", "created_at": _iso(compact_dt), "content": "checkpoint summary"},
        ])
        telem = self._collect()
        ctx = telem["active_ctx"]
        self.assertIsNotNone(ctx)
        self.assertEqual(ctx["state"], "compacted_pending")
        # Preserves pre-compact token figure while pending next planner turn measurement
        self.assertEqual(ctx["context_tokens"], 200000)
        self.assertEqual(ctx["compacted_before"], 200000)
        self.assertTrue(ctx["compacted_at"])
        # Peak context remains 200K for Coach hygiene checks
        self.assertEqual(telem["coach_sessions"][0]["signals"]["ctx_peak"], 200000)
        self.assertTrue(telem["coach_sessions"][0]["signals"]["compacted"])

    def test_c_compact_then_turn_measures_new_size_and_savings(self) -> None:
        cid = "33333333-3333-3333-3333-333333333333"
        compact_dt = self.now - datetime.timedelta(minutes=3)
        _write_transcript(self.brain, cid, [
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(minutes=12)), "content": "<USER_REQUEST>heavy task</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(minutes=6)), "model": "Gemini 4 Carbon", "input_tokens": 40000, "cache_read_tokens": 160000, "output_tokens": 1000, "content": "step 1"},
            {"type": "USER_INPUT", "created_at": _iso(compact_dt), "content": "<USER_REQUEST>/compact</USER_REQUEST>"},
            {"type": "CHECKPOINT", "created_at": _iso(compact_dt), "content": "summary"},
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(minutes=2)), "content": "<USER_REQUEST>go</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(minutes=1)), "model": "Gemini 4 Carbon", "input_tokens": 18000, "cache_read_tokens": 50000, "output_tokens": 800, "content": "resumed"},
        ])
        telem = self._collect()
        ctx = telem["active_ctx"]
        self.assertIsNotNone(ctx)
        self.assertEqual(ctx["state"], "measured")
        self.assertEqual(ctx["context_tokens"], 68000)
        self.assertEqual(ctx["compactions_count"], 1)
        lc = ctx["last_compaction"]
        self.assertIsNotNone(lc)
        self.assertEqual(lc["before"], 200000)
        self.assertEqual(lc["after"], 68000)
        self.assertEqual(lc["saved_pct"], 66.0)
        # Session peak stays 200K
        self.assertEqual(telem["coach_sessions"][0]["signals"]["ctx_peak"], 200000)

    def test_d_picks_latest_human_prompt_session_over_newer_mtime_subagent(self) -> None:
        human_cid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        subagent_cid = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

        # Human session had latest event at now - 2m, but older file mtime (-300s)
        _write_transcript(self.brain, human_cid, [
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(minutes=3)), "content": "<USER_REQUEST>real user prompt</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(minutes=2)), "model": "Gemini 4 Carbon", "input_tokens": 10000, "cache_read_tokens": 35000, "output_tokens": 400, "content": "human reply"},
        ], mtime_offset_sec=-300.0)

        # Subagent session has NO <USER_REQUEST> human prompt (or older event), but newer file mtime (+100s)
        _write_transcript(self.brain, subagent_cid, [
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(minutes=1)), "content": "Subagent task brief without user request tag"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(minutes=1)), "model": "Gemini 4 Hydrogen", "input_tokens": 5000, "cache_read_tokens": 2000, "output_tokens": 200, "content": "subagent done"},
        ], mtime_offset_sec=100.0)

        telem = self._collect()
        ctx = telem["active_ctx"]
        self.assertIsNotNone(ctx)
        self.assertEqual(ctx["session_id"], "aaaaaaaa")
        self.assertEqual(ctx["context_tokens"], 45000)

        # Also test two human sessions where mtime order != event timestamp order
        older_event_newer_mtime = "cccccccc-cccc-cccc-cccc-cccccccccccc"
        _write_transcript(self.brain, older_event_newer_mtime, [
            {"type": "USER_INPUT", "created_at": _iso(self.now - datetime.timedelta(hours=2)), "content": "<USER_REQUEST>earlier chat</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": _iso(self.now - datetime.timedelta(hours=2)), "model": "Gemini 4 Carbon", "input_tokens": 90000, "cache_read_tokens": 20000, "output_tokens": 300, "content": "old"},
        ], mtime_offset_sec=500.0)

        telem2 = self._collect()
        self.assertEqual(telem2["active_ctx"]["session_id"], "aaaaaaaa")


class SkillFacetsAndOverrideTests(unittest.TestCase):
    def test_skill_status_and_category_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sk_dir = root / "skills" / "custom-widget"
            sk_dir.mkdir(parents=True)
            (sk_dir / "SKILL.md").write_text("---\nname: Custom Widget\ndescription: Misc helper\n---\n# Custom\n", encoding="utf-8")

            sk2_dir = root / "skills" / "used-tool"
            sk2_dir.mkdir(parents=True)
            (sk2_dir / "SKILL.md").write_text("---\nname: Used Tool\ndescription: Helper\n---\n# Used\n", encoding="utf-8")

            state_dir = root / ".agy-dashboard"
            state_dir.mkdir(parents=True)
            override_file = state_dir / "skill_categories.json"
            override_file.write_text(json.dumps({"custom-widget": "Custom Bucket"}), encoding="utf-8")

            with mock.patch.object(collectors, "GEMINI_DIR", root), \
                 mock.patch.object(collectors, "PLUGINS_DIR", root / "plugins"), \
                 mock.patch.object(collectors, "AGY_STATE_DIR", state_dir):
                items = collectors.collect_skills({"used-tool": {"count": 3, "last_used": "2026-12-11 20:00"}})

            by_id = {x["id"]: x for x in items}
            self.assertEqual(by_id["custom-widget"]["status"], "unused")
            self.assertEqual(by_id["custom-widget"]["category"], "Custom Bucket")
            self.assertEqual(by_id["used-tool"]["status"], "used")


if __name__ == "__main__":
    unittest.main()
