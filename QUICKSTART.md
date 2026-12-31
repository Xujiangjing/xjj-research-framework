# Quick start

[中文步骤](README_CN.md) · [User guide](docs/USER_GUIDE.md)

## Install

Use macOS or Linux with Git, Python 3.12, the Python venv module and OpenSSH with SSH signing support. On Windows, use a Linux environment such as WSL. The optional uv tool manages the virtual environment when available. The demo does not require a Claude subscription.

In an empty parent directory, run the following one command at a time. Stop if a step fails.

```bash
git clone https://github.com/Xujiangjing/xjj-research-framework.git my-research
cd my-research
git remote remove origin
sh setup.sh
```

Disconnect only the fresh clone. Skip removal if you cloned your own private repository. The script installs packages inside `.venv`, validates project files, checks the fictional review, and runs the test suite. Tests use temporary fixtures, including throwaway test signing keys. They do not need your signing key. Some tests need a local loopback socket.

## ZIP download

Download [the current ZIP](https://github.com/Xujiangjing/xjj-research-framework/archive/refs/heads/main.zip). Extract it outside any existing repository. Keep hidden folders such as `.claude`. Research roles check that scripts are committed and unchanged. In the fresh extraction, inspect the files **before** adding credentials or personal work. Run these commands from its root.

```bash
git init
git add .
git diff --cached --stat
```

Review what was staged. If this is the clean framework, finish with the following.

```bash
git commit -m "Start my private research workspace"
sh setup.sh
```

Git may require a local author name and email for the initial commit. There is no need to push. Use a private destination if you later sync your work.

## First project

The [fictional example](docs/advisory-example.json) contains a debate about group error. Check it with the first command below. The second registers a local project once. The examples remain outside the formal evidence ledger.

```bash
.venv/bin/python scripts/advisory.py check docs/advisory-example.json
.venv/bin/python scripts/lab.py init-project --project demo --title "Group errors in a fictional classifier"
.venv/bin/python scripts/lab.py status --project demo
.venv/bin/python scripts/lab.py gate --project demo
```

Expect `literature-discovery`. The last command intentionally exits 1 with `gate is closed` for a fresh project. Read the list of missing items. Collect the search log, literature matrix, verified claims and independent audit before attempting to advance. Use a different ID for actual research, with 2–64 lowercase letters, digits or hyphens and an alphanumeric first character.

## Optional integrations

- **Claude Code** — Review [settings](.claude/settings.json), [hooks](.claude/hooks) and [roles](.claude/agents) before trusting the workspace. Use your own account. Start `claude --agent research-director` here. Check `/agents`, `/hooks` and `/sandbox`. Ask for a read-only explanation of the demo gate before authorising further work. The configuration defaults to Chinese replies and English records.
- **Live search** — For an optional public query, run `.venv/bin/python scripts/academic_search.py search "group calibration" --source arxiv --limit 3 --unscoped`. This sends your query externally and logs it locally outside the project. Follow [the search guide](docs/ACADEMIC_SEARCH.md) for other sources. The [.env.example](.env.example) file only lists variable names. Inject secrets from your own shell or secret manager. Never paste them into chat, tracked files or command arguments.
- **Approvals** — The template ships without trusted signers. Follow [section 2 of the user guide](docs/USER_GUIDE.md) in your private copy. Enrol only your public key. Pin its fingerprint locally and in your private CI configuration. Read the exact request before signing it yourself.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing Python or pip | Use Python 3.12 with venv support, or install uv. Without uv, try `PYTHON=python3.12 sh setup.sh` in a fresh clone. |
| Script not committed | Check `git status --short` and `git ls-files scripts/lab.py`. Review changes and use the ZIP instructions if needed. |
| No agents or hooks | Start from the folder containing `.claude`. Review the files, confirm workspace trust and restart Claude Code. |
| Sandbox unavailable | Check local sandbox prerequisites via `/sandbox`. Run offline checks in your own terminal while resolving the issue. |
| Duplicate project | Run `status` with the existing ID. Use a new ID for a separate project. |
| Search returns limited results | Inspect source status, rate limits and your own credentials. Failed requests do not establish novelty. |
