# Architecture

## Components

| Part | Purpose |
|---|---|
| `workflows/lifecycle.json` | Phases, required artifacts, audits, approvals and permitted transitions |
| `workflows/schemas/` | JSON schemas for every record |
| `workflows/allowed_signers` | The PI's public signing key |
| `scripts/lab.py` | Validator, and the supported writer of audits, approval requests and transitions |
| `scripts/check_decision.py` | Unmodified copy of the `research-agent` skill's validator, used for legacy records |
| `scripts/academic_search.py` | Academic Search Gateway: the only route to scholarly APIs. `gateway_http.py` holds the key, rate limit, cache and retries; `gateway_sources.py` holds the source adapters; `gateway_openreview.py` interprets OpenReview notes and removes what is not public. See `ACADEMIC_SEARCH.md` |
| `scripts/document_gateway.py` | Document Gateway: downloads papers and pages from approved hosts, stores them read-only outside Git, logs their origin and prints their text marked as untrusted. See `DOCUMENT_GATEWAY.md` |
| `.claude/agents/` | Ten existing roles plus three read-only advisory roles |
| `.claude/hooks/guard.py` | Blocks direct edits to protected records and role violations, direct calls to scholarly APIs, and downloads fed straight to an interpreter, inside Claude Code. Limits research roles to plain commands and committed scripts, and asks the PI before high-risk commands |
| `.claude/settings.json` | Permission rules, hooks and the Bash sandbox: no network, limited writes and no credentials for shell commands |
| `.claude/hooks/activate_venv.sh` | Puts the project's `.venv` first on `PATH` for every Bash command of a Claude Code session |
| `.github/workflows/validate.yml` | Repeats validation, the append-only check and unit tests |

## Data layout

A project uses a folder of the same name under `research/`, `literature/`, `evidence/`, `hypotheses/`, `experiments/`, `results/`, `reviews/`, `audits/` and `decisions/`.

## How a gate works

1. The phase is derived by replaying `decisions/<id>/NNNN-*.json`. Each record contains the hash of the previous one, so there is no editable "current phase" field.
2. The gate digest is a SHA-256 over the project, phase, chain head, and the path and hash of every phase artifact and evidence record.
3. An audit stores that digest. Any change to the artifacts, evidence or history gives a new digest and makes the audit stale.
4. A FAIL audit blocks its digest even if a PASS exists for the same digest.
5. An approval stores the digest and the hashes of the audits, and needs the PI's SSH signature.
6. After GO, the covered files are frozen. PIVOT reopens the target phase and everything after it; those gates need new audits and approvals.

## Reporting lines

The PI starts the Integrity Auditor. The Research Director may launch only the six existing producers and three advisory roles in its `Agent(...)` list. Claude Code applies that list only when the director runs as the main session (`claude --agent research-director`), so run it that way.

The optional [advisory panel](ADVISORY_REVIEW.md) uses separate first drafts, a technical comparison, independent evidence checks and an area-chair recommendation. `scripts/advisory.py` checks the self-reported packet. It cannot change the gate or prove independence. The three new profiles have only Read, Grep and Glob. The hook also denies other tools for them when invoked. Existing contributors retain their existing formal permissions.

## Which layer catches what

| Threat | Local hook | `lab.py` | CI | PI signature |
|---|---|---|---|---|
| Missing or stale audit | | yes | yes | |
| Director issues an integrity audit | yes | declared role only | declared role only | |
| Edited gated files or history | partly | yes | yes | |
| Deleted FAIL audit | partly | no | yes, once pushed | |
| API key in a command or file | yes, by text match | | | |
| Invented or altered review quote | | yes, against the log it names | yes, against the log it names | |
| Gateway evidence labelled above its log | | yes, if it names the log | yes, if it names the log | |
| Role runs temporary, inline or downloaded code | yes, by text match | | | |
| Shell command opens the network or writes outside the project | the sandbox, not the hook | | | |
| Forged human approval | yes | yes | yes | yes |
| Replaced PI key | yes | only if pinned | only if pinned | |

## Research memory

The coordinator uses [research memory](../knowledge/README.md) to search live project claims and optional append-only cards. The reader reuses the lab's evidence validation and independent verification rules. The dependency is one-way. Gates, audits, decisions and human approvals never depend on these notes. The append-only comparison protects committed cards and a repository test checks structure. [AGENTS.md](../AGENTS.md) describes client handoffs. Runtime protections depend on the client.
