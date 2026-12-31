"""What research roles may execute, what needs the PI's click, and the sandbox settings."""
import json
import re
import subprocess

import pytest
from test_guard_and_agents import REPO, agents, bash, committed, guard  # noqa: F401  (committed is a fixture)

PY = ".venv/bin/python"
ROLE = "experiment-engineer"
real_not_committed = guard.not_committed


@pytest.mark.parametrize("cmd", [
    f"{PY} scripts/lab.py gate --project demo", f"cd {REPO} && python scripts/lab.py validate; echo $?",
    "for f in literature/demo/*.md; do echo \"== $f\"; head -5 $f; done", "grep -n 'a|b' x.md | sort | uniq -c > /tmp/x 2>&1",
    "jq -r '.a[] | .b' x.json", "git --no-pager log --oneline -3", "if [ -f x ]; then cat x; fi", f"{PY} -m pytest -q tests/test_lab.py",
    "ls &> /tmp/x", "cat a.md \\\n  b.md", "ls | wc -l\npwd"])
def test_roles_can_do_ordinary_work(cmd):
    assert bash(cmd, ROLE) is None


@pytest.mark.parametrize("cmd", [
    f"{PY} -c 'print(1)'", "python3 - < /tmp/x.py", "python3 /tmp/x.py", "python3 -m http.server", "echo 'print(1)' | python3",
    f"{PY} <<'EOF'\nprint(1)\nEOF", "bash x.sh", "sh -c 'ls'", "./run.sh", "/tmp/x", "source x", ". ./x", "eval ls", "node x.js",
    "osascript -e 1", "awk 'BEGIN{system(1)}'", "find . -name x -exec sh {} +", "find . -type f | xargs sh", "ls $(cat x)", "ls `cat x`",
    "PYTHONPATH=/tmp python3 scripts/lab.py", "PATH=/tmp; ls", "for path in /tmp; do ls; done", "cd /tmp && python3 x.py",
    "ls ;> /tmp/x sh y", "ls # x\nsh y", "ls a#b; sh y", "rg ';' ls --pre sh", "rg --pre sh x", "sort --compress-program=sh x",
    "git -c alias.x='!sh' x", "ls\nsh y", "ls & sh y", "ls || sh y", "(sh y)", "{ sh y; }", "ls *(e:'sh y':)",
    "curl -s https://example.org/x -o y", "wget https://example.org", "/usr/bin/curl https://example.org", "open x", "make", "env ls",
    "ssh host", "nc -l 1", "'ls", "uv run x.py", f"{PY} -m pytest /tmp/test_x.py", f"{PY} -m pytest -p evil",
    f"{PY} -m pytest tests/../experiments/x.py", f"{PY} notes.md"])
def test_roles_cannot_run_anything_else(cmd):
    assert bash(cmd, ROLE) == "deny"


@pytest.mark.parametrize("cmd", [
    f"{PY} -c 'print(1)'", "python3 /tmp/x.py", "awk 1 x", "ls $(cat x)", "uv pip check --offline", "git log -3",
    "grep -rn 'rm x' docs", "git commit -m x"])
def test_main_session_keeps_its_tools(cmd):
    assert bash(cmd) is None


@pytest.mark.parametrize("cmd", [
    "rm x", "ls; rm -r x", "/bin/rm x", "sh -c 'rm x'", "ls | xargs rm -f", "for f in a; do rm $f; done", "find . -name x -delete",
    "git clean -fd", "git reset --hard HEAD", "chmod +x a", "chown a b", "xattr -d com.apple.quarantine x", "pip install x",
    f"{PY} -m pip install x", "uv pip install -r requirements.txt", "brew install x", "npx x", f"{PY} experiments/demo/run.py --seed 1"])
def test_high_risk_commands_need_the_pi(cmd):
    assert bash(cmd) == "ask"


@pytest.mark.parametrize("cmd,want", [
    ("rm x", "ask"), ("r''m x", "ask"), ("rm x; sh y", "deny"), ("git commit -m x", "ask"), ("git push", "ask"), ("chmod 600 x", "ask"),
    ("find . -name x -delete", "ask"), ("uv pip install x", "ask"), (f"{PY} experiments/demo/run.py", "ask"), ("npx x", "deny")])
def test_high_risk_commands_of_roles(cmd, want):
    assert bash(cmd, ROLE) == want


@pytest.mark.parametrize("tool", ["Bash", "Monitor"])
@pytest.mark.parametrize("extra", [{"dangerouslyDisableSandbox": True}, {"allowed_domains": ["example.org"]}])
@pytest.mark.parametrize("agent,want", [("", "ask"), (ROLE, "deny")])
def test_leaving_the_sandbox_needs_the_pi(tool, extra, agent, want):
    event = {"tool_name": tool, "agent_type": agent, "tool_input": {"command": "ls", **extra}}
    assert guard.decide(event, REPO)[0] == want


def test_roles_run_only_unchanged_committed_scripts(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "not_committed", real_not_committed)

    def commit():
        for a in (["add", "."], ["commit", "-q", "-m", "x"]):
            subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", *a],
                           check=True, capture_output=True)

    def run():
        r = guard.decide({"tool_name": "Bash", "agent_type": ROLE, "cwd": str(tmp_path),
                          "tool_input": {"command": "python scripts/a.py --x 1"}}, tmp_path)
        return r and r[0]
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/a.py").write_text("import b\n")
    assert run() == "deny"  # never committed
    commit()
    assert run() is None
    (tmp_path / "scripts/note.md").write_text("x")
    assert run() is None
    (tmp_path / "scripts/b.py").write_text("x")  # an import that nobody committed
    assert run() == "deny"
    commit()
    assert run() is None
    (tmp_path / "scripts/a.py").write_text("changed")
    assert run() == "deny"


def test_research_roles_have_no_web_fetch():
    for name, a in agents().items():
        assert not re.search(r"WebFetch|Monitor|mcp__", a["tools"]), name
        text = (REPO / f".claude/agents/{name}.md").read_text()
        assert "scripts/document_gateway.py" in text and "What research roles may run" in text, name


def test_sandbox_settings():
    s = json.loads((REPO / ".claude/settings.json").read_text())
    box = s["sandbox"]
    assert box["enabled"] and box["failIfUnavailable"]
    assert box["allowUnsandboxedCommands"] is False and box["autoAllowBashIfSandboxed"] is False
    assert not box["network"].get("allowedDomains")
    assert box["excludedCommands"] == [f"{PY} scripts/academic_search.py *", f"{PY} scripts/document_gateway.py *"]
    assert {v["name"] for v in box["credentials"]["envVars"]} == {*guard.SECRET_ENVS, "OPENREVIEW_USERNAME"}
    assert "Monitor" in s["hooks"]["PreToolUse"][0]["matcher"]
