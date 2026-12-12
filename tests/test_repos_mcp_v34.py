"""Unit and HTTP security gate tests for AGY Dashboard v3.4 Pro Tabs (Repos Hub & MCP/Plugins)."""

from __future__ import annotations

import datetime
import json
import os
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
import coach  # noqa: E402
import collectors  # noqa: E402
from test_actions import _dispatch  # noqa: E402


def _git(repo_dir: Path, *args: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if env_override:
        env.update(env_override)
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=10.0,
    )


def _init_temp_repo(
    repo_dir: Path,
    remote_url: str = "",
    author_name: str = "Happy Tester",
    author_email: str = "tester@example.com",
    subject: str = "feat(core): initial commit",
    body: str = "Why:\n- Bootstrap test repo.\n\nChanges:\n- Add README.md",
) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init")
    _git(repo_dir, "checkout", "-b", "main")
    if author_name and author_email:
        _git(repo_dir, "config", "user.name", author_name)
        _git(repo_dir, "config", "user.email", author_email)
    if remote_url:
        _git(repo_dir, "remote", "add", "origin", remote_url)
    (repo_dir / "README.md").write_text("# Test Repo\n", encoding="utf-8")
    _git(repo_dir, "-c", f"user.name={author_name or 'Tmp'}", "-c", f"user.email={author_email or 'tmp@example.com'}", "add", "README.md")
    _git(
        repo_dir,
        "-c", f"user.name={author_name or 'Tmp'}",
        "-c", f"user.email={author_email or 'tmp@example.com'}",
        "commit", "-m", subject, "-m", body,
    )


class MultiAccountReposTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.repos_parent = self.home / "source" / "repos"
        self.extra_dir = self.home / "custom-work"
        self.state_dir = self.home / ".agy-dashboard"
        for p in (self.repos_parent, self.extra_dir, self.state_dir):
            p.mkdir(parents=True, exist_ok=True)

        _init_temp_repo(
            self.repos_parent / "alpha-app",
            remote_url="https://github.com/learnaiwithhappy/alpha-app.git",
            author_email="learnaiwithhappy@users.noreply.github.com",
            subject="feat(home): add gauge ticks",
            body="Why:\n- Match CVD rules.\n\nChanges:\n- Add 70/85 ticks.",
        )
        _init_temp_repo(
            self.repos_parent / "beta-tool",
            remote_url="git@github.com:bsookying/beta-tool.git",
            author_email="bsookying@users.noreply.github.com",
            subject="wip",
            body="",
        )
        _init_temp_repo(
            self.extra_dir / "gamma-local",
            remote_url="",
            subject="docs: quick note",
            body="",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_multi_account_discovery_quality_and_extra_roots(self) -> None:
        with mock.patch.object(collectors, "HOME", self.home), \
             mock.patch.object(collectors, "KNOWLEDGE_DIR", self.home / "knowledge"), \
             mock.patch.object(collectors, "REPOS_CONFIG_PATH", self.state_dir / "repos_config.json"):
            base_repos = collectors.collect_git_health()
            self.assertEqual({r["name"] for r in base_repos}, {"alpha-app", "beta-tool"})

            (self.state_dir / "repos_config.json").write_text(
                json.dumps({"extra_roots": ["~/custom-work"]}),
                encoding="utf-8",
            )
            with_extra = collectors.collect_git_health()
            by_name = {r["name"]: r for r in with_extra}
            self.assertEqual(set(by_name.keys()), {"alpha-app", "beta-tool", "gamma-local"})
            self.assertEqual(by_name["alpha-app"]["account"], "learnaiwithhappy")
            self.assertEqual(by_name["alpha-app"]["remote_slug"], "learnaiwithhappy/alpha-app")
            self.assertEqual(by_name["alpha-app"]["last_commit"]["quality"]["tier"], "good")
            self.assertEqual(by_name["beta-tool"]["account"], "bsookying")
            self.assertEqual(by_name["beta-tool"]["last_commit"]["quality"]["tier"], "terse")
            self.assertIn("Last commit wasn't conventional", by_name["beta-tool"]["warnings"])
            self.assertEqual(by_name["gamma-local"]["account"], "Local-only")
            self.assertEqual(by_name["gamma-local"]["last_commit"]["quality"]["tier"], "partial")

            meta = collectors.build_repos_meta(with_extra)
            self.assertEqual({a["account"] for a in meta["accounts"]}, {"learnaiwithhappy", "bsookying", "Local-only"})
            self.assertGreaterEqual(len(meta["recent_commits_feed"]), 3)


class RepoActionsAndCommitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.state_dir = self.home / ".agy-dashboard"
        self.gemini_md = self.home / ".gemini" / "config" / "GEMINI.md"
        self.repo_ok = self.home / "source" / "repos" / "demo-repo"
        self.repo_no_id = self.home / "source" / "repos" / "no-id-repo"
        self.extra_dir = self.home / "extra-repos"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.gemini_md.parent.mkdir(parents=True, exist_ok=True)
        self.extra_dir.mkdir(parents=True, exist_ok=True)

        _init_temp_repo(self.repo_ok, remote_url="https://github.com/learnaiwithhappy/demo-repo.git")
        _init_temp_repo(self.repo_no_id, remote_url="", author_name="", author_email="")

        repo_map = {"demo-repo": self.repo_ok, "no-id-repo": self.repo_no_id}
        self.engine = actions.ActionEngine(
            state_dir=self.state_dir,
            gemini_md_path=self.gemini_md,
            skill_roots={"Personal": self.home / ".gemini" / "config" / "skills"},
            repo_lookup=lambda k: repo_map.get(k),
            wall_clock=lambda: datetime.datetime(2026, 12, 12, 0, 10, 0, tzinfo=datetime.timezone.utc),
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_repos_set_roots_masks_home_and_undoes(self) -> None:
        with self.assertRaises(actions.ActionError) as bad_ctx:
            self.engine.preview("repos.set_roots", {"extra_roots": [str(self.home / "does-not-exist")]})
        self.assertEqual(bad_ctx.exception.status, 400)

        with mock.patch.object(collectors, "HOME", self.home):
            prev = self.engine.preview("repos.set_roots", {"extra_roots": [str(self.extra_dir)]})
            res = self.engine.apply(prev["preview_id"])
            saved = self.engine.repos_config_path.read_text(encoding="utf-8")
            self.assertIn("~/extra-repos", saved)
            self.assertNotIn(str(self.home), saved)

            self.engine.undo(res["action_id"])
            self.assertFalse(self.engine.repos_config_path.exists())

    def test_inspect_selective_commit_validation_and_safe_soft_reset_undo(self) -> None:
        # Modify existing README.md and create two dirty files
        (self.repo_ok / "README.md").write_text("# Updated Header\n", encoding="utf-8")
        (self.repo_ok / "untracked.txt").write_text("hello untracked line\n", encoding="utf-8")
        (self.repo_ok / "leave_dirty.txt").write_text("do not commit yet\n", encoding="utf-8")

        with mock.patch.object(collectors, "HOME", self.home):
            inspected = self.engine.inspect_repo_for_commit("demo-repo")
        self.assertTrue(inspected["identity_ok"])
        fmap = {f["path"]: f for f in inspected["files"]}
        self.assertIn("+# Updated Header", fmap["README.md"]["diff"])
        self.assertIn("+ hello untracked line", fmap["untracked.txt"]["diff"])

        # Missing git identity -> 412
        (self.repo_no_id / "README.md").write_text("dirty\n", encoding="utf-8")
        with mock.patch.object(self.engine, "_read_repo_identity", return_value=("", "", False)):
            with self.assertRaises(actions.ActionError) as id_ctx:
                self.engine.preview(
                    "git.commit",
                    {
                        "repo": "no-id-repo",
                        "files": ["README.md"],
                        "subject": "feat: add change",
                        "body": "Why:\n- Explain change clearly.",
                    },
                )
            self.assertEqual(id_ctx.exception.status, 412)

        # Non-conventional subject & short body -> 400
        for bad_params in (
            {"repo": "demo-repo", "files": ["README.md"], "subject": "wip", "body": "Why:\n- Long enough body"},
            {"repo": "demo-repo", "files": ["README.md"], "subject": "feat(ui): valid subject", "body": "short"},
            {"repo": "demo-repo", "files": ["../evil.txt"], "subject": "feat(ui): valid subject", "body": "Why:\n- Long enough body"},
        ):
            with self.assertRaises(actions.ActionError) as bad_c:
                self.engine.preview("git.commit", bad_params)
            self.assertEqual(bad_c.exception.status, 400)

        # Selective commit: commit README.md only, leave leave_dirty.txt & untracked.txt untouched
        head_before = _git(self.repo_ok, "rev-parse", "HEAD").stdout.strip()
        with mock.patch.object(collectors, "HOME", self.home):
            prev = self.engine.preview(
                "git.commit",
                {
                    "repo": "demo-repo",
                    "files": ["README.md"],
                    "subject": "docs(readme): update header",
                    "body": "Why:\n- Clarify title.\n\nChanges:\n- Update README.md.",
                },
            )
            res = self.engine.apply(prev["preview_id"])

        head_after = _git(self.repo_ok, "rev-parse", "HEAD").stdout.strip()
        self.assertNotEqual(head_after, head_before)
        st_after = _git(self.repo_ok, "status", "--porcelain").stdout
        self.assertIn("leave_dirty.txt", st_after)
        self.assertNotIn(" M README.md", st_after)

        # Undo soft-resets back to head_before cleanly
        self.engine.undo(res["action_id"])
        self.assertEqual(_git(self.repo_ok, "rev-parse", "HEAD").stdout.strip(), head_before)

        # If HEAD moves afterwards, a new commit undo is blocked with 409
        prev2 = self.engine.preview(
            "git.commit",
            {
                "repo": "demo-repo",
                "files": ["README.md"],
                "subject": "docs(readme): recommit header",
                "body": "Why:\n- Reapply.\n\nChanges:\n- Commit README.md.",
            },
        )
        res2 = self.engine.apply(prev2["preview_id"])
        (self.repo_ok / "leave_dirty.txt").write_text("second commit\n", encoding="utf-8")
        _git(self.repo_ok, "add", "leave_dirty.txt")
        _git(self.repo_ok, "commit", "-m", "chore: move head")
        with self.assertRaises(actions.ActionError) as moved_ctx:
            self.engine.undo(res2["action_id"])
        self.assertEqual(moved_ctx.exception.status, 409)


class GhCacheAndMcpZeroSecretTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.gemini = self.home / ".gemini"
        self.state_dir = self.home / ".agy-dashboard"
        for p in (self.gemini / "config" / "plugins" / "stitch", self.gemini / "antigravity-cli" / "mcp" / "playwright", self.state_dir):
            p.mkdir(parents=True, exist_ok=True)
        self.gemini_md = self.gemini / "config" / "GEMINI.md"
        self.gemini_md.write_text("# Rules\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_gh_status_http_gate_and_5min_cache(self) -> None:
        gh_calls: list[list[str]] = []
        now_t = [100.0]

        def fake_runner(cmd, **_kw):
            gh_calls.append(cmd)
            if "pr" in cmd:
                return subprocess.CompletedProcess(cmd, 0, json.dumps([{"number": 7, "title": "v3", "headRefName": "main", "url": "https://x"}]), "")
            return subprocess.CompletedProcess(cmd, 0, json.dumps([{"status": "completed", "conclusion": "success", "name": "CI"}]), "")

        gh_cache = actions.GhStatusCache(runner=fake_runner, gh_resolver=lambda: "gh.exe", clock=lambda: now_t[0])
        engine = actions.ActionEngine(self.state_dir, self.gemini_md, {"Personal": self.gemini / "config" / "skills"})
        token = "v34-test-token"
        handler_cls = agy_dashboard.make_handler(
            port=8765,
            token=token,
            engine=engine,
            gh_checker=gh_cache,
            repos_provider=lambda: [{"name": "agy-dashboard", "remote_slug": "learnaiwithhappy/agy-dashboard"}],
        )

        # Missing token -> 403
        raw_bad = (
            b"POST /api/repos/gh_status HTTP/1.1\r\n"
            b"Host: 127.0.0.1:8765\r\nOrigin: http://127.0.0.1:8765\r\n"
            b"Content-Type: application/json\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}"
        )
        c_bad, _, _ = _dispatch(handler_cls, raw_bad)
        self.assertEqual(c_bad, 403)

        def post_gh(force: bool = False) -> dict:
            raw_b = json.dumps({"force": force}).encode("utf-8")
            req = (
                f"POST /api/repos/gh_status HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n"
                f"Origin: http://127.0.0.1:8765\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(raw_b)}\r\nX-AGY-Token: {token}\r\nConnection: close\r\n\r\n"
            ).encode("utf-8") + raw_b
            c, _, b = _dispatch(handler_cls, req)
            self.assertEqual(c, 200)
            return json.loads(b)

        first = post_gh(False)
        self.assertTrue(first["gh_available"])
        self.assertEqual(first["repos"]["agy-dashboard"]["open_prs"], 1)
        self.assertEqual(len(gh_calls), 2)

        # Within 5 min -> cache hit (no extra gh calls)
        now_t[0] = 200.0
        second = post_gh(False)
        self.assertTrue(second["repos"]["agy-dashboard"]["cached"])
        self.assertEqual(len(gh_calls), 2)

    def test_mcp_never_leaks_secrets_parses_tools_counts_usage_and_coach_card(self) -> None:
        secret = "SUPER_SECRET_DO_NOT_LEAK_999"
        mcp_cfg = self.gemini / "config" / "mcp_config.json"
        mcp_cfg.write_text(
            json.dumps({
                "mcpServers": {
                    "playwright": {
                        "command": "npx",
                        "args": ["-y", "@playwright/mcp@latest", f"--api-key={secret}"],
                        "env": {"SECRET_TOKEN": secret},
                        "headers": {"Authorization": f"Bearer {secret}"},
                    },
                    "supabase": {
                        "url": "https://mcp.supabase.com/mcp",
                        "headers": {"Authorization": f"Bearer {secret}"},
                    },
                }
            }),
            encoding="utf-8",
        )
        (self.gemini / "config" / ".mcp_secrets.json").write_text(json.dumps({"token": secret}), encoding="utf-8")
        (self.gemini / "antigravity-cli" / "mcp" / "playwright" / "browser_snapshot.json").write_text(
            json.dumps({
                "name": "browser_snapshot",
                "description": "Capture accessibility snapshot",
                "parameters": {"properties": {"depth": {}, "target": {}}},
            }),
            encoding="utf-8",
        )
        p_skill = self.gemini / "config" / "plugins" / "stitch" / "skills" / "stitch"
        p_skill.mkdir(parents=True, exist_ok=True)
        (p_skill / "SKILL.md").write_text("---\nname: stitch\ndescription: Stitch UI\n---\n", encoding="utf-8")

        with mock.patch.object(collectors, "MCP_CONFIG_PATH", mcp_cfg), \
             mock.patch.object(collectors, "PLUGINS_DIR", self.gemini / "config" / "plugins"), \
             mock.patch.object(collectors, "MCP_SCHEMAS_DIR", self.gemini / "antigravity-cli" / "mcp"):
            res = collectors.collect_mcp_and_plugins(
                mcp_usage={"playwright": {"calls_7d": 3, "calls_30d": 5, "last_used": "2026-12-11 20:00"}},
                skill_usage={"stitch": {"count": 2, "last_used": "2026-12-11 19:00"}},
            )

        serialized = json.dumps(res)
        self.assertNotIn(secret, serialized)
        by_srv = {s["name"]: s for s in res["mcp_servers"]}
        self.assertEqual(by_srv["playwright"]["tools_count"], 1)
        self.assertEqual(by_srv["playwright"]["calls_7d"], 3)
        self.assertEqual(by_srv["playwright"]["calls_30d"], 5)
        self.assertEqual(by_srv["supabase"]["calls_30d"], 0)
        self.assertEqual(res["plugins"][0]["used_count_30d"], 2)

        playbook = coach.build_coach_playbook([], [], "", mcp_servers=res["mcp_servers"])
        card = next((c for c in playbook if c["id"] == "eff-unused-mcp"), None)
        self.assertIsNotNone(card)
        self.assertIn("supabase", card["why"])


if __name__ == "__main__":
    unittest.main()
