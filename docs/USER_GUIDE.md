# User Guide

Run commands from the repository root.

## 1. Set up

```bash
uv venv .venv && uv pip install -p .venv/bin/python -r requirements.txt
.venv/bin/python scripts/lab.py validate
.venv/bin/python -m pytest -q
```

Restart Claude Code in this folder and accept the workspace trust prompt so that the agents and hooks load. Check with `/agents` and `/hooks`. From then on, start `claude` in this folder without activating anything: a SessionStart hook puts `.venv` on the `PATH` of every command that Claude runs. It does not change your own terminal.

## 2. Create the PI signing key (only for signed actions)

Work in your own private copy. The distribution trusts no signer. Use your own terminal. Check for existing files first and never overwrite an existing key. If necessary, choose a unique key path and use it consistently in all signing commands. Create the directory with `mkdir -p -m 700 ~/.ssh` if missing.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/xjj_research_pi -C xjj-research-pi
```

Set a **passphrase**, and do not add this key to `ssh-agent`. Without both precautions, any local process could sign for you. Then enrol the public key:

```bash
echo "principal-investigator namespaces=\"xjj-research-approval\" $(cut -d' ' -f1,2 ~/.ssh/xjj_research_pi.pub)" >> workflows/allowed_signers
ssh-keygen -lf ~/.ssh/xjj_research_pi.pub
```

In your own GitHub copy, put the `SHA256:...` fingerprint in the GitHub repository variable `PI_KEY_FINGERPRINT` (Settings → Secrets and variables → Actions → Variables). For local checks, export the same value as `RESEARCH_PI_KEY_FINGERPRINT`.

## 3. Work on a project

```bash
.venv/bin/python scripts/lab.py init-project --project my-project --title "Working title"
.venv/bin/python scripts/lab.py gate --project my-project     # lists what is still missing
claude --agent research-director                              # coordinate and produce artifacts
```

Record evidence and claims as JSON files named after their id.

`evidence/my-project/sources/EV-0001.json`

```json
{"id": "EV-0001", "project": "my-project", "kind": "primary_source",
 "recorded_by": "literature-reviewer", "recorded_at": "2026-01-01T00:00:00Z",
 "source": {"title": "Exact title", "identifier": "arXiv:0000.00000", "url": "https://arxiv.org/abs/0000.00000",
            "location": "Section 5, Table 3", "access_level": "sections", "statement": "What the source says"}}
```

`evidence/my-project/claims/CL-0001.json`

```json
{"id": "CL-0001", "project": "my-project", "text": "The claim", "label": "AUTHOR_REPORTED", "material": true,
 "author_role": "literature-reviewer", "created_at": "2026-01-01T00:00:00Z",
 "evidence_ids": ["EV-0001"], "based_on": []}
```

A different role then writes `evidence/my-project/verifications/CL-0001-citation-tracer.json`. Copy the hashes from `lab.py hash --project my-project --claim CL-0001`:

```json
{"claim_id": "CL-0001", "claim_sha256": "...", "evidence": [{"id": "EV-0001", "sha256": "..."}],
 "project": "my-project", "verified_by": "citation-tracer", "verified_at": "2026-01-01T00:00:00Z",
 "method": "Opened Section 5 and compared Table 3", "outcome": "supports"}
```

Search with the gateway described in `docs/ACADEMIC_SEARCH.md`. Semantic Scholar needs your own `S2_API_KEY` in the environment. For a key-free search use `--source arxiv`. Never put credentials in the repository. The optional `.venv/bin/python scripts/academic_search.py doctor` runs live requests and can report failures for unconfigured services.

OpenReview searches need no account. Whole review threads need your own OpenReview login, because OpenReview does not serve them to anonymous clients. In your own terminal (zsh or bash), before starting `claude`:

```bash
export OPENREVIEW_USERNAME='you@example.org'
read -rs OPENREVIEW_PASSWORD && export OPENREVIEW_PASSWORD     # not echoed, not in the shell history
```

An account with a second factor needs a session token in `OPENREVIEW_TOKEN` instead. Never type a credential into a chat with Claude.

### Resume a research question

Follow [the shared working agreement](../AGENTS.md) in either client. The coordinator can run `.venv/bin/python scripts/memory.py search "term"` to inspect claims and notes, and `.venv/bin/python scripts/memory.py check` to validate note structure and references. See [research memory](../knowledge/README.md) for history, negative results and exploratory plans. Use the PI's scope. These commands do not create formal records.

### Optional second opinion

Start `claude --agent research-director` as the main session. Ask for “advisory screening only” with a registered project, question, permitted materials and cost ceiling. Follow the [panel instructions and offline example](ADVISORY_REVIEW.md). You receive an advisory memo. No laboratory decision is recorded. Restart after changing role definitions and check `/agents` and `/hooks`.

## 4. Audit

Exit the director session. In a normal `claude` session, say:

```text
Use the research-integrity-auditor agent on project my-project, current phase.
```

Use `statistics-reviewer` and `reproducibility-auditor` in the same way when the gate asks for them. Do not edit anything between the audit and the transition.

## 5. Approve (PI only)

```bash
.venv/bin/python scripts/lab.py request-approval --project my-project --type FINAL_RESEARCH_QUESTION --scope "Question as in research-question.md"
ssh-keygen -Y sign -f ~/.ssh/xjj_research_pi -n xjj-research-approval decisions/my-project/approvals/<file>.json
```

Types: `FINAL_RESEARCH_QUESTION`, `GPU_EXPERIMENT` (add `--max-gpu-hours`), `PAID_API` (add `--max-paid` and `--currency`), `PUBLISH_RESEARCH`, `SUBMIT_PAPER`. Request `SUBMIT_PAPER` before leaving `paper-writing`.

## 6. Decide

```bash
.venv/bin/python scripts/lab.py transition --project my-project --decision GO --rationale "..." --requested-by research-director
.venv/bin/python scripts/lab.py transition --project my-project --decision PIVOT --to hypothesis-generation --rationale "..." --requested-by principal-investigator
.venv/bin/python scripts/lab.py authorize --project my-project --action PAID_API
```

`NO-GO` closes the project permanently. `BLOCK` keeps the phase and records why.

## 7. Keep research private

Use a dedicated private repository for your work. Check `git remote -v` and the destination visibility before sharing. Inspect changes, including literature logs and any generated documents, and stage files individually. Keep credentials out of Git. Enable the validation workflow in your private copy and require a passing check where available. Review all changes to the workflow, trust configuration and permissions yourself.

## What research roles may run

Start research with `claude --agent research-director`. The rules for roles apply to that session and to the thirteen agents in `.claude/agents/`, not to a plain `claude` session.

| | Research roles | Plain session |
|---|---|---|
| Plain commands (`ls`, `cat`, `grep`, `find`, `jq`, `sed`, `git log` and similar), pipes and loops | yes | yes |
| Python scripts in this repository that are committed and unchanged, with no uncommitted code in the same folder | yes | yes |
| `.venv/bin/python -m pytest` on `tests/` | yes | yes |
| Inline code, here-documents, command substitution, `awk`, temporary or downloaded scripts, `curl` | refused | allowed, inside the sandbox |
| Deleting files, changing permissions, installing software, running code under `experiments/` or `results/`, `git push` | the PI is asked | the PI is asked |
| `git commit` and other Git commands that change the repository | the PI is asked | by permission mode |
| Leaving the sandbox or opening the network for one command | refused | the PI is asked |

A commit is therefore the review step for code: once a script is committed, research roles can run it. Read it before you approve the commit.

## The sandbox

`.claude/settings.json` turns on Claude Code's Bash sandbox. Claude's shell commands can write only to this folder and a temporary folder, not to `scripts/`, `.claude/`, `.venv/` or the trust root, and have no approved network host. The search and OpenReview credentials are removed from their environment.

- The two gateway scripts run outside the sandbox, because they need the network and the credentials. Give each its own plain command, exactly `.venv/bin/python scripts/academic_search.py ...` or `.venv/bin/python scripts/document_gateway.py ...`. With a pipe, a redirection, `cd` or another command in the same call it stays in the sandbox and cannot connect.
- Install packages yourself, in your own terminal or with the `!` prefix.
- Tests that need a local server are skipped in the sandbox. CI runs them.
- The sandbox covers shell commands only, not the Read, Write, WebFetch and WebSearch tools or hooks. Anthropic states that it is not a security boundary. For real isolation use a container, a virtual machine or a separate macOS account.
- A repository cannot forbid new hosts outright. For that, set `"sandbox": {"network": {"strictAllowlist": true}}` in your own `~/.claude/settings.json`. It applies to all your projects.

Check it after a restart with `/sandbox`.

## Troubleshooting

The hook matches command text, so it can block a harmless shell command that merely mentions a protected path or the signing command. Use the Write tool for documents, or run the command yourself.
