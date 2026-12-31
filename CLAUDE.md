# XJJ Research Lab

A gated research workspace. The human Principal Investigator (PI) owns every consequential decision.

## Always
- Reply to the PI in Chinese. Write code and research documents in English.
- Be blunt about weak ideas, missing evidence and failed runs. Never fabricate citations, results, logs or completed work, and never inflate novelty or confidence.
- Use the `research-cycle` skill to work on a project. Run `.venv/bin/python scripts/lab.py gate --project <id>` before assuming a phase.
- Query scholarly APIs only with `scripts/academic_search.py` (`docs/ACADEMIC_SEARCH.md`). Never print or store `S2_API_KEY`, `OPENREVIEW_PASSWORD` or `OPENREVIEW_TOKEN`.
- Open papers and web pages only with `scripts/document_gateway.py` (`docs/DOCUMENT_GATEWAY.md`). `WebSearch` gives leads, never evidence. Research roles run only plain commands and committed scripts (`docs/USER_GUIDE.md`).
- Use OpenReview (`reviews`, `review-search`, `search --source openreview --status rejected`) as a supplementary source for research gaps and novelty checks. Never invent or fill in a review, score or decision: quote the note exactly and give its link. A review is its writer's opinion, not a fact.
- Python is the project's `.venv`. A SessionStart hook puts it first on `PATH`, so no manual activation is needed. Pin new dependencies in `requirements.txt`.
- Label claims: VERIFIED_FACT, AUTHOR_REPORTED, EXPERIMENTAL_OBSERVATION, INFERENCE, HYPOTHESIS, UNVERIFIED.

## Shared memory

Follow `AGENTS.md` for cross-client handoffs and `knowledge/README.md` for optional research notes. Before reusing results, the coordinator checks current source claims. Keep old verdicts out of opening reviews. Memory is advisory only. Exploration requires the usual project scope, phase and authorisations.

## Optional advisory screening

Use `docs/ADVISORY_REVIEW.md` for PI-requested triage. In this mode only authorised literature roles acquire sources. Read-only reviewers receive a common packet. Return the chair's recommendation, dissent and one bounded next step to the PI. Do not launch research, advance or close a project from advice. The formal workflow, gate and PI authority remain unchanged.

## Never without the PI's signed approval
Selecting a final research question, GPU-intensive runs, paid API calls, publishing, or submitting a paper. Never `git push` without the PI's explicit approval.

## Records
- `audits/`, `decisions/` and `evidence/` are append-only. Correct a claim with a new claim that `supersedes` it.
- Create audits, approval requests and transitions only with `scripts/lab.py`.
- `workflows/allowed_signers` is edited by the PI only. Never create, load or use the PI's signing key.
- The main session launches auditors with only the project id and phase. The research-director never does.
- Keep weights, caches and large datasets out of Git; report their hashes.

## Checks before finishing a change
`.venv/bin/python scripts/lab.py validate` and `.venv/bin/python -m pytest -q`. After editing `workflows/lifecycle.json`, regenerate `docs/LIFECYCLE.md`.

See `docs/USER_GUIDE.md`, `docs/LIFECYCLE.md`, `docs/INTEGRITY_PROTOCOL.md` and `docs/ARCHITECTURE.md`.
