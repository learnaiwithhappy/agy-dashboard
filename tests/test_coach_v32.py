"""Unit tests for AGY Dashboard v3.2 — Coach Brain (Habits Score, Tool Habits, Tip of the Day, Swarm Traces, Session Stories)."""

import datetime
import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import actions  # noqa: E402
import agy_dashboard  # noqa: E402
import coach  # noqa: E402
import collectors  # noqa: E402
from test_actions import _dispatch  # noqa: E402


SKILLS = [
    {"id": "docker-expert", "source": "Curated CLI", "desc": "Docker & containers", "used_count": 0},
    {"id": "systematic-debugging", "source": "Personal", "desc": "Root-cause debugging", "used_count": 0},
]


def _make_session(sid, credits=1.0, savings=0.0, tools=5, **signals):
    sig = {
        "corrections": [],
        "error_sigs": {},
        "max_streak": ("", 0),
        "themes": [],
        "skills_loaded": [],
        "ctx_peak": 40_000,
        "compacted": False,
        "top_tools": [],
    }
    sig.update(signals)
    return {
        "id": sid,
        "title": f"Session {sid}",
        "primary_model": "Gemini 4 Carbon",
        "turns": 4,
        "tools": tools,
        "credits": credits,
        "cache_hit_pct": 80.0,
        "last_turn_ctx": sig["ctx_peak"],
        "coach": {"recommended": "Gemini 4 Carbon", "reason": "Lighter tier", "savings_cr": savings},
        "signals": sig,
    }


class HabitsScoreTests(unittest.TestCase):
    def test_score_bounds_and_wow_delta(self):
        good_cur = [_make_session("c1", credits=1.0, savings=0.0, themes=["containers"], skills_loaded=["docker-expert"])]
        bad_prev = [
            _make_session(
                "p1",
                credits=10.0,
                savings=7.5,
                ctx_peak=220_000,
                compacted=False,
                max_streak=("run_command", 8),
                error_sigs={"traceback": 4},
                themes=["containers"],
            )
        ]
        res = coach.compute_habits_score(good_cur, bad_prev, SKILLS, [])
        self.assertGreaterEqual(res["score"], 0)
        self.assertLessEqual(res["score"], 100)
        self.assertEqual(len(res["pillars"]), 4)
        self.assertTrue(all(0 <= p["score"] <= 25 for p in res["pillars"]))
        self.assertIsNotNone(res["prev_score"])
        self.assertGreater(res["delta"], 0)

    def test_no_prev_sessions_sets_delta_none(self):
        cur = [_make_session("c1", credits=5.0, savings=3.5, ctx_peak=190_000, compacted=False)]
        res = coach.compute_habits_score(cur, [], SKILLS, [])
        self.assertIsNone(res["prev_score"])
        self.assertIsNone(res["delta"])
        self.assertGreaterEqual(len(res["top_actions"]), 1)


class ToolHabitsTests(unittest.TestCase):
    def test_tool_habits_all_signals(self):
        raw = {
            "counts_7d": Counter({"run_command": 24, "read_file": 16, "edit_file": 8}),
            "counts_prev": Counter({"run_command": 10, "read_file": 16, "edit_file": 8}),
            "failures_7d": Counter({"run_command": 6}),
            "tool_err_sigs": {"run_command": Counter({"sandbox-permission": 4, "python-alias": 2})},
            "tool_tokens_7d": Counter({"run_command": 40_000, "read_file": 25_000, "edit_file": 10_000}),
            "wasted_events": [
                {"tool": "read_file", "kind": "duplicate_read", "session_id": "abc", "detail": "~/foo.py"},
                {"tool": "run_command", "kind": "repeated_command", "session_id": "abc", "detail": "git status"},
            ],
            "daily_tools": [{"date": "2026-12-11", "label": "Fri 12/11", "calls": 48}],
            "shell_file_writes": 3,
            "full_file_reads": 10,
        }
        th = coach.build_tool_habits(raw)
        self.assertEqual(th["total_calls_7d"], 48)
        self.assertEqual(th["total_failures_7d"], 6)
        self.assertEqual(th["failure_rate_pct"], 12.5)
        self.assertEqual(th["wasted_calls_7d"], 2)
        self.assertGreater(th["wow_pct"], 0)
        sugg_ids = {s["id"] for s in th["suggestions"]}
        self.assertIn("th-fail-rate", sugg_ids)
        self.assertIn("th-wasted-calls", sugg_ids)
        self.assertIn("th-shell-writes", sugg_ids)
        fams = {m["family"] for m in th["mix"]}
        self.assertTrue({"Read", "Write", "Exec"}.issubset(fams))


class SessionStoryAndTrySuppressionTests(unittest.TestCase):
    def test_efficient_session_hides_try_chips(self):
        s = _make_session("clean1", credits=0.8, savings=0.0, ctx_peak=40_000)
        coach.enrich_session_story(s, SKILLS, [])
        self.assertFalse(s["needs_attention"])
        self.assertEqual(s["improvement_score"], 0)
        self.assertEqual(s["skill_hints"], [])
        self.assertEqual(len(s["story_lines"]), 3)

    def test_friction_session_shows_rich_try_chips(self):
        s = _make_session("frict1", credits=6.0, savings=4.5, themes=["containers"], ctx_peak=180_000)
        coach.enrich_session_story(s, SKILLS, [])
        self.assertTrue(s["needs_attention"])
        self.assertGreater(s["improvement_score"], 0)
        self.assertIn("model-tier", s["friction_tags"])
        self.assertIn("context-bloat", s["friction_tags"])
        self.assertIn("missed-skill", s["friction_tags"])
        self.assertEqual(len(s["skill_hints"]), 1)
        hint = s["skill_hints"][0]
        self.assertEqual(hint["slug"], "docker-expert")
        self.assertTrue(hint["why"])
        self.assertTrue(hint["how_it_helps"])
        self.assertTrue(hint["copy_prompt"])


class TipOfTheDayTests(unittest.TestCase):
    def test_tip_selection_and_state_transitions(self):
        # Untried slash commands come first
        out = coach.build_tip_of_the_day({"/compact"}, SKILLS, tips_state={}, today_iso="2026-12-11")
        self.assertIsNotNone(out["tip"])
        self.assertNotEqual(out["tip"]["id"], "tip-cmd-compact")

        # Complete & mute_all via ActionEngine + HTTP gate
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            engine = actions.ActionEngine(
                state_dir=tpath / "state",
                gemini_md_path=tpath / "GEMINI.md",
                skill_roots={"Personal": tpath / "pskills", "Community Pack": tpath / "cskills"},
            )
            r1 = engine.update_tip_state("complete", "tip-cmd-plan", "2026-12-11")
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["completed_count"], 1)

            r2 = engine.update_tip_state("mute_all", "", "2026-12-11")
            self.assertTrue(r2["muted_all"])

            # Verify HTTP POST /api/action/tip enforces X-AGY-Token & Origin (in-memory, zero sockets)
            token = "test-v32-token"
            handler_cls = agy_dashboard.make_handler(port=8765, token=token, engine=engine)
            raw_body = json.dumps({"op": "unmute_all"}).encode("utf-8")

            # Missing token -> 403
            req_no_tok = (
                f"POST /api/action/tip HTTP/1.1\r\n"
                f"Host: 127.0.0.1:8765\r\n"
                f"Origin: http://127.0.0.1:8765\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(raw_body)}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("utf-8") + raw_body
            code1, _, body1 = _dispatch(handler_cls, req_no_tok)
            self.assertEqual(code1, 403)
            self.assertEqual(json.loads(body1.decode("utf-8"))["code"], "bad_token")

            # Valid token -> 200
            req_ok = (
                f"POST /api/action/tip HTTP/1.1\r\n"
                f"Host: 127.0.0.1:8765\r\n"
                f"Origin: http://127.0.0.1:8765\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(raw_body)}\r\n"
                f"X-AGY-Token: {token}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("utf-8") + raw_body
            code2, _, body2 = _dispatch(handler_cls, req_ok)
            self.assertEqual(code2, 200)
            self.assertFalse(json.loads(body2.decode("utf-8"))["muted_all"])


class SwarmTraceCollectorTests(unittest.TestCase):
    def test_swarm_subagent_overkill_and_stall_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp)
            conv = brain / ("1" * 36)
            log_dir = conv / ".system_generated" / "logs"
            log_dir.mkdir(parents=True)
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            events = [
                {"type": "USER_INPUT", "created_at": now_iso, "content": "<USER_REQUEST>Research codebase</USER_REQUEST>"},
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": now_iso,
                    "model": "gemini-4-neon",
                    "input_tokens": 5000,
                    "cache_read_tokens": 10000,
                    "output_tokens": 500,
                    "tool_calls": [
                        {"name": "invoke_subagent", "args": {"TypeName": "research", "Role": "Codebase Researcher", "Model": "inherit"}},
                        {"name": "send_message", "args": {"Recipient": "sub1", "Message": "ping 1"}},
                        {"name": "send_message", "args": {"Recipient": "sub1", "Message": "ping 2"}},
                        {"name": "send_message", "args": {"Recipient": "sub1", "Message": "ping 3"}},
                        {"name": "send_message", "args": {"Recipient": "sub1", "Message": "ping 4"}},
                    ],
                },
            ]
            (log_dir / "transcript.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
            with mock.patch.object(collectors, "BRAIN_DIR", brain):
                telem = collectors.collect_transcript_telemetry()
            st = telem["swarm_traces"]
            self.assertEqual(st["total_runs_7d"], 1)
            self.assertEqual(st["overkill_count"], 1)
            self.assertEqual(st["stalls_count"], 1)
            self.assertEqual(st["runs"][0]["role"], "Codebase Researcher")


if __name__ == "__main__":
    unittest.main()
