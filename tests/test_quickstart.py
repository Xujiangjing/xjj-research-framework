"""Run the first-use commands in a disposable empty workspace."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_first_project_in_clean_copy(tmp_path, monkeypatch):
    monkeypatch.delenv("RESEARCH_PI_KEY_FINGERPRINT", raising=False)
    shutil.copytree(ROOT / "workflows", tmp_path / "workflows")
    (tmp_path / "workflows/allowed_signers").write_text("# No keys enrolled\n")
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__"))

    def run(*args, expected=0):
        result = subprocess.run([sys.executable, "scripts/lab.py", *args], cwd=tmp_path,
                                capture_output=True, text=True)
        assert result.returncode == expected, result.stdout + result.stderr
        return result.stdout + result.stderr

    run("validate")
    run("init-project", "--project", "demo", "--title", "Fictional group errors")
    assert "literature-discovery" in run("status", "--project", "demo")
    assert "gate is closed" in run("gate", "--project", "demo", expected=1)
    run("validate")
    assert not (tmp_path / "decisions").exists()
