"""Unit and HTTP security gate tests for AGY Dashboard v3.3 Skills Manager & Audio Briefing."""

from __future__ import annotations

import datetime
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import actions  # noqa: E402
import agy_dashboard  # noqa: E402
import audio_briefing  # noqa: E402
import coach  # noqa: E402
import collectors  # noqa: E402
from test_actions import _dispatch  # noqa: E402


def _write_skill(root: Path, slug: str, desc: str, name: str | None = None) -> None:
    d = root / slug
    d.mkdir(parents=True, exist_ok=True)
    nm = name or slug
    (d / "SKILL.md").write_text(
        f"---\nname: {nm}\ndescription: {desc}\n---\n\n# {nm}\n\n{desc}\n",
        encoding="utf-8",
    )


class SkillsBudgetAndRecommendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.gemini = self.root / ".gemini"
        self.state_dir = self.root / ".agy-dashboard"
        self.personal = self.gemini / "config" / "skills"
        self.plugins = self.gemini / "config" / "plugins"
        self.curated = self.gemini / "antigravity-cli" / "skills"
        self.community = self.gemini / "skills"
        self.personal_dis = self.gemini / "config" / "skills-disabled"
        self.community_dis = self.gemini / "skills-disabled"
        for p in (self.personal, self.plugins, self.curated, self.community, self.personal_dis, self.community_dis):
            p.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_disabled_scan_and_hidden_by_budget_and_coach_card(self) -> None:
        _write_skill(self.personal, "my-flutter-helper", "Personal Flutter workflow helper.")
        _write_skill(self.personal_dis, "paused-personal", "Paused personal workflow.")
        _write_skill(self.community_dis, "paused-comm", "Paused community skill.")
        # Create 255 Community Pack skills so >250 active skills trigger hidden_by_budget
        for i in range(255):
            _write_skill(self.community, f"comm-skill-{i:03d}", f"Generic tool {i}.")

        with mock.patch.object(collectors, "GEMINI_DIR", self.gemini), \
             mock.patch.object(collectors, "PLUGINS_DIR", self.plugins), \
             mock.patch.object(collectors, "SKILL_CATEGORIES_PATH", self.state_dir / "skill_categories.json"):
            skills = collectors.collect_skills({"comm-skill-000": {"count": 2, "last_used": "2026-12-11 10:00"}})

        by_id = {s["id"]: s for s in skills}
        self.assertTrue(by_id["my-flutter-helper"]["enabled"])
        self.assertEqual(by_id["my-flutter-helper"]["status"], "used" if False else "unused")
        self.assertFalse(by_id["my-flutter-helper"]["hidden_by_budget"])
        self.assertFalse(by_id["paused-personal"]["enabled"])
        self.assertEqual(by_id["paused-personal"]["status"], "disabled")
        self.assertTrue(by_id["paused-personal"]["toggleable"])
        self.assertFalse(by_id["paused-comm"]["enabled"])
        self.assertEqual(by_id["paused-comm"]["status"], "disabled")

        meta = collectors.compute_skills_budget_meta(skills)
        self.assertEqual(meta["enabled_count"], 256)
        self.assertEqual(meta["disabled_count"], 2)
        self.assertEqual(meta["hidden_count"], 6)
        self.assertEqual(meta["unused_community_trim_count"], 254)

        playbook = coach.build_coach_playbook([], skills, "")
        budget_card = next((c for c in playbook if c["id"] == "eff-skill-budget"), None)
        self.assertIsNotNone(budget_card)
        self.assertIn("6 active skills", budget_card["title"])

    def test_recommended_skills_3_signal_scoring_and_diversification(self) -> None:
        skills = [
            {
                "id": "my-deploy-flow", "name": "my-deploy-flow", "desc": "Personal deploy flow",
                "source": "Personal", "plugin": "", "priority": 1, "enabled": True,
                "used_count": 0, "category": "Cloud, DevOps & Containers",
            },
            {
                "id": "rc-1", "name": "rc-1", "desc": "RevenueCat paywall",
                "source": "Plugin", "plugin": "revenuecat", "priority": 2, "enabled": True,
                "used_count": 0, "category": "Flutter & Mobile",
            },
            {
                "id": "rc-2", "name": "rc-2", "desc": "RevenueCat entitlements",
                "source": "Plugin", "plugin": "revenuecat", "priority": 2, "enabled": True,
                "used_count": 0, "category": "Flutter & Mobile",
            },
            {
                "id": "rc-3", "name": "rc-3", "desc": "RevenueCat flutter charts",
                "source": "Plugin", "plugin": "revenuecat", "priority": 2, "enabled": True,
                "used_count": 0, "category": "Flutter & Mobile",
            },
            {
                "id": "systematic-debugging", "name": "systematic-debugging", "desc": "Structured debugging workflow",
                "source": "Curated CLI", "plugin": "", "priority": 3, "enabled": True,
                "used_count": 0, "category": "Testing & QA",
            },
            {
                "id": "flutter-expert", "name": "flutter-expert", "desc": "Flutter Dart 3 architect",
                "source": "Community Pack", "plugin": "", "priority": 4, "enabled": True,
                "used_count": 0, "category": "Flutter & Mobile",
            },
            {
                "id": "already-used", "name": "already-used", "desc": "Already used skill",
                "source": "Personal", "plugin": "", "priority": 1, "enabled": True,
                "used_count": 3, "category": "Other",
            },
            {
                "id": "disabled-skill", "name": "disabled-skill", "desc": "Disabled skill",
                "source": "Personal", "plugin": "", "priority": 1, "enabled": False,
                "used_count": 0, "category": "Other",
            },
        ]
        sessions = [
            {
                "id": "sess-1",
                "signals": {
                    "themes": ["flutter"],
                    "error_sigs": {"traceback": 2},
                    "max_streak": ("run_command", 2),
                },
            }
        ]
        repos = [{"name": "beerjudgemobilev1", "path_masked": "~/source/repos/beerjudgemobilev1"}]
        playbook = [{"id": "pb-1", "kind": "underused_skill", "skill_slug": "flutter-expert", "already_covered": False}]

        recs = coach.build_recommended_skills(skills, sessions, repos, playbook, limit=6)
        rec_ids = [r["id"] for r in recs]
        self.assertNotIn("already-used", rec_ids)
        self.assertNotIn("disabled-skill", rec_ids)
        self.assertIn("my-deploy-flow", rec_ids)
        self.assertIn("flutter-expert", rec_ids)
        # Diversification: at most 2 from revenuecat plugin
        self.assertLessEqual(sum(1 for r in recs if r.get("plugin") == "revenuecat"), 2)
        for r in recs:
            self.assertTrue(r["why_it_fits"])
            self.assertIn(r["id"], r["starter_prompt"])


class SkillActionsV33Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.gemini = self.root / ".gemini"
        self.state_dir = self.root / ".agy-dashboard"
        self.gemini_md = self.gemini / "config" / "GEMINI.md"
        self.gemini_md.parent.mkdir(parents=True, exist_ok=True)
        self.skill_roots = {
            "Personal": self.gemini / "config" / "skills",
            "Plugin": self.gemini / "config" / "plugins",
            "Curated CLI": self.gemini / "antigravity-cli" / "skills",
            "Community Pack": self.gemini / "skills",
        }
        for p in self.skill_roots.values():
            p.mkdir(parents=True, exist_ok=True)
        self.used_slugs = {"used-comm-skill"}
        self.engine = actions.ActionEngine(
            state_dir=self.state_dir,
            gemini_md_path=self.gemini_md,
            skill_roots=self.skill_roots,
            used_slugs_provider=lambda: set(self.used_slugs),
            wall_clock=lambda: datetime.datetime(2026, 12, 11, 23, 50, 0, tzinfo=datetime.timezone.utc),
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_skill_set_category_override_reset_and_undo(self) -> None:
        _write_skill(self.skill_roots["Personal"], "custom-skill", "Generic helper.")
        prev = self.engine.preview("skill.set_category", {"slug": "custom-skill", "category": "Testing & QA"})
        res = self.engine.apply(prev["preview_id"])

        with mock.patch.object(collectors, "GEMINI_DIR", self.gemini), \
             mock.patch.object(collectors, "PLUGINS_DIR", self.skill_roots["Plugin"]), \
             mock.patch.object(collectors, "SKILL_CATEGORIES_PATH", self.engine.skill_categories_path):
            items = collectors.collect_skills({})
        sk = next(s for s in items if s["id"] == "custom-skill")
        self.assertEqual(sk["category"], "Testing & QA")
        self.assertTrue(sk["category_overridden"])

        # Reset override removes slug
        prev_r = self.engine.preview("skill.set_category", {"slug": "custom-skill", "category": "reset"})
        res_r = self.engine.apply(prev_r["preview_id"])
        self.assertNotIn("custom-skill", json.loads(self.engine.skill_categories_path.read_text(encoding="utf-8")))

        # Undo restores previous override from .bak
        self.engine.undo(res_r["action_id"])
        self.assertEqual(
            json.loads(self.engine.skill_categories_path.read_text(encoding="utf-8")).get("custom-skill"),
            "Testing & QA",
        )
        # Undo first write removes file (before_sha == absent)
        self.engine.undo(res["action_id"])
        self.assertFalse(self.engine.skill_categories_path.exists())

    def test_batch_trim_and_category_pack_protections_and_undo(self) -> None:
        _write_skill(self.skill_roots["Personal"], "my-personal", "Personal tool.")
        _write_skill(self.skill_roots["Plugin"] / "plug-a" / "skills", "plug-skill", "Plugin skill.")
        _write_skill(self.skill_roots["Curated CLI"], "cli-skill", "Curated skill.")
        _write_skill(self.skill_roots["Community Pack"], "used-comm-skill", "Used community pytest runner.")
        _write_skill(self.skill_roots["Community Pack"], "starred-comm", "Bookmarked community playwright runner.")
        _write_skill(self.skill_roots["Community Pack"], "trim-me-qa", "Unused community pytest runner.")
        _write_skill(self.skill_roots["Community Pack"], "trim-me-web", "Unused react frontend helper.")

        # Category pack disable on Testing & QA protects used & starred
        prev_pack = self.engine.preview(
            "skill.batch_toggle",
            {"mode": "category_pack", "category": "Testing & QA", "op": "disable", "protected_slugs": ["starred-comm"]},
        )
        res_pack = self.engine.apply(prev_pack["preview_id"])
        self.assertFalse((self.skill_roots["Community Pack"] / "trim-me-qa").exists())
        self.assertTrue((Path(str(self.skill_roots["Community Pack"]) + "-disabled") / "trim-me-qa").exists())
        self.assertTrue((self.skill_roots["Community Pack"] / "used-comm-skill").exists())
        self.assertTrue((self.skill_roots["Community Pack"] / "starred-comm").exists())
        self.assertTrue((self.skill_roots["Community Pack"] / "trim-me-web").exists())

        # Undo restores trim-me-qa
        self.engine.undo(res_pack["action_id"])
        self.assertTrue((self.skill_roots["Community Pack"] / "trim-me-qa").exists())

        # 1-Click Trim Unused moves both trim-me-qa and trim-me-web, keeping Personal/Plugin/CLI/Used/Starred
        prev_trim = self.engine.preview(
            "skill.batch_toggle",
            {"mode": "trim_unused", "op": "disable", "protected_slugs": ["starred-comm"]},
        )
        res_trim = self.engine.apply(prev_trim["preview_id"])
        self.assertFalse((self.skill_roots["Community Pack"] / "trim-me-qa").exists())
        self.assertFalse((self.skill_roots["Community Pack"] / "trim-me-web").exists())
        self.assertTrue((self.skill_roots["Personal"] / "my-personal").exists())
        self.assertTrue((self.skill_roots["Curated CLI"] / "cli-skill").exists())
        self.assertTrue((self.skill_roots["Community Pack"] / "used-comm-skill").exists())
        self.assertTrue((self.skill_roots["Community Pack"] / "starred-comm").exists())

        # Undo restores both trimmed folders
        self.engine.undo(res_trim["action_id"])
        self.assertTrue((self.skill_roots["Community Pack"] / "trim-me-qa").exists())
        self.assertTrue((self.skill_roots["Community Pack"] / "trim-me-web").exists())


class AudioBriefingAndSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir = self.root / ".agy-dashboard"
        self.gemini_md = self.root / "GEMINI.md"
        self.gemini_md.write_text("# Rules\n", encoding="utf-8")
        self.fake_nlm = self.root / "nlm.exe"
        self.fake_nlm.write_text("stub", encoding="utf-8")
        self.token = "audio-test-token-777"
        self.payload = {
            "recommended_skills": [
                {
                    "id": "flutter-expert",
                    "name": "flutter-expert",
                    "desc": "Flutter 3 architect",
                    "source": "Community Pack",
                    "plugin": "",
                    "category": "Flutter & Mobile",
                    "why_it_fits": "Matches 2 recent flutter chats",
                    "starter_prompt": "Use the flutter-expert skill to help me with ",
                }
            ],
            "skills_budget_meta": {"enabled_count": 260, "budget_limit": 250, "hidden_count": 10, "unused_community_trim_count": 200},
            "skills": [],
        }

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_audio_pipeline_mocked_nlm_reuses_notebook_and_serves_file(self) -> None:
        calls: list[list[str]] = []

        def fake_runner(cmd, **_kwargs):
            calls.append(cmd)
            sub = cmd[1:3]
            if sub == ["login", "--check"]:
                return subprocess.CompletedProcess(cmd, 0, "OK", "")
            if sub == ["notebook", "list"]:
                return subprocess.CompletedProcess(cmd, 0, json.dumps([{"id": "nb-999", "title": "AGY Skills Briefing"}]), "")
            if sub == ["source", "add"]:
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"source_id": "src-1"}), "")
            if sub == ["audio", "create"]:
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"artifact_id": "art-42"}), "")
            if sub == ["studio", "status"]:
                return subprocess.CompletedProcess(cmd, 0, json.dumps([{"artifact_id": "art-42", "status": "completed"}]), "")
            if sub == ["download", "audio"]:
                out_idx = cmd.index("--output") + 1
                Path(cmd[out_idx]).write_bytes(b"FAKE-M4A-AUDIO-DATA")
                return subprocess.CompletedProcess(cmd, 0, "downloaded", "")
            return subprocess.CompletedProcess(cmd, 1, "", "unexpected")

        mgr = audio_briefing.AudioBriefingManager(
            state_dir=self.state_dir,
            payload_provider=lambda: self.payload,
            runner=fake_runner,
            binary_resolver=lambda: self.fake_nlm,
            poll_interval_sec=0.0,
        )
        res = mgr.start_generation(fmt="brief", length="short", async_run=False)
        self.assertTrue(res["ok"])
        st = mgr.status(force_auth_check=False)
        self.assertEqual(st["job"]["state"], "done")
        fname = st["job"]["filename"]
        self.assertTrue(fname.endswith(".m4a"))
        self.assertIn("nb-999", st["notebook_url"])
        self.assertFalse(any("login" in c and "--check" not in c for c in calls))

        # HTTP GET /api/audio/file/<fname> succeeds with media-src CSP
        engine = actions.ActionEngine(self.state_dir, self.gemini_md, {"Personal": self.root / "ps"})
        handler_cls = agy_dashboard.make_handler(port=8765, token=self.token, engine=engine, audio_manager=mgr)

        req_ok = f"GET /api/audio/file/{fname} HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n".encode("utf-8")
        code, headers, body = _dispatch(handler_cls, req_ok)
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("content-type"), "audio/mp4")
        self.assertIn("media-src 'self'", headers.get("content-security-policy", ""))
        self.assertEqual(body, b"FAKE-M4A-AUDIO-DATA")

        # Traversal & wrong extension blocked with 404
        for bad_path in ("/api/audio/file/../../GEMINI.md", "/api/audio/file/test.exe", "/api/audio/file/notebook_state.json"):
            req_bad = f"GET {bad_path} HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n".encode("utf-8")
            bcode, _, _ = _dispatch(handler_cls, req_bad)
            self.assertEqual(bcode, 404)

        # Cross-site fetch blocked with 403
        req_xs = (
            f"GET /api/audio/file/{fname} HTTP/1.1\r\n"
            "Host: 127.0.0.1:8765\r\nSec-Fetch-Site: cross-site\r\nConnection: close\r\n\r\n"
        ).encode("utf-8")
        xcode, _, _ = _dispatch(handler_cls, req_xs)
        self.assertEqual(xcode, 403)

    def test_audio_http_gates_and_logged_out_412(self) -> None:
        mgr = audio_briefing.AudioBriefingManager(
            state_dir=self.state_dir,
            payload_provider=lambda: self.payload,
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "Profile not found"),
            binary_resolver=lambda: self.fake_nlm,
            poll_interval_sec=0.0,
        )
        engine = actions.ActionEngine(self.state_dir, self.gemini_md, {"Personal": self.root / "ps"})
        handler_cls = agy_dashboard.make_handler(port=8765, token=self.token, engine=engine, audio_manager=mgr)

        # Missing token on /api/audio/status -> 403
        code_no_tok, _, _ = _dispatch(handler_cls, b"GET /api/audio/status HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n")
        self.assertEqual(code_no_tok, 403)

        # Valid token on /api/audio/status -> 200 with nlm_authenticated=False & markdown fallback
        code_st, _, body_st = _dispatch(
            handler_cls,
            f"GET /api/audio/status HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nX-AGY-Token: {self.token}\r\nConnection: close\r\n\r\n".encode("utf-8"),
        )
        self.assertEqual(code_st, 200)
        st = json.loads(body_st)
        self.assertFalse(st["nlm_authenticated"])
        self.assertIn("flutter-expert", st["markdown_report"])
        self.assertIn("nlm.exe", st["login_bat_content"])

        # POST /api/audio/generate with bad enum -> 400; logged out -> 412; bad origin -> 403
        def post_audio(body: dict, origin: str = "http://127.0.0.1:8765") -> tuple[int, dict]:
            raw = json.dumps(body).encode("utf-8")
            req = (
                f"POST /api/audio/generate HTTP/1.1\r\n"
                f"Host: 127.0.0.1:8765\r\n"
                f"Origin: {origin}\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(raw)}\r\n"
                f"X-AGY-Token: {self.token}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("utf-8") + raw
            c, _, b = _dispatch(handler_cls, req)
            return c, json.loads(b)

        c_orig, _ = post_audio({"format": "brief"}, origin="https://evil.example")
        self.assertEqual(c_orig, 403)

        c_fmt, _ = post_audio({"format": "invalid_fmt"})
        self.assertEqual(c_fmt, 400)

        c_auth, d_auth = post_audio({"format": "brief", "length": "short"})
        self.assertEqual(c_auth, 412)
        self.assertEqual(d_auth["code"], "nlm_not_ready")

    def test_snapshot_bundle_has_no_raw_import_export(self) -> None:
        html = agy_dashboard.render_page({"skills": [], "windows": []}, inline=True, token="secret-should-strip")
        self.assertNotIn("secret-should-strip", html)
        self.assertNotIn('import {', html)
        self.assertNotIn('export function', html)
        self.assertIn("renderSkills", html)
        self.assertIn("previewAndApplyAction", html)


if __name__ == "__main__":
    unittest.main()
