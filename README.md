# XJJ Research Framework

[中文指南](README_CN.md) · [Quick start](QUICKSTART.md) · [Research lifecycle](docs/LIFECYCLE.md) · [User guide](docs/USER_GUIDE.md)

A Git workspace for taking a research question from the first literature search to a paper. Keep the claim, its source, the independent check and the decision together. The principal investigator (PI) decides when work may proceed.

**Try it locally** with a fictional example. Installation downloads dependencies. The sample checks use no API keys, model calls or live papers.

```bash
git clone https://github.com/Xujiangjing/xjj-research-framework.git my-research
cd my-research
git remote remove origin
sh setup.sh
```

Use a new folder. Removing the remote disconnects only this new local clone. For ongoing work, keep your own copy private. The [setup guide](QUICKSTART.md) also covers ZIP downloads, Git setup, credentials and troubleshooting.

## Try a question

*Can a classifier make fewer than 1% errors overall and still fail badly for a small group?* Inspect the [fictional review](docs/advisory-example.json) and [four linked notes](docs/memory-example.json). Compare the original hypothesis, a counterexample and a revised test. The files are examples, outside the live project ledger.

```bash
.venv/bin/python scripts/lab.py init-project --project demo --title "Group errors in a fictional classifier"
.venv/bin/python scripts/lab.py status --project demo
```

The project starts in `literature-discovery`. A closed gate is expected. Use [the walkthrough](QUICKSTART.md#first-project) to see what is missing.

## How the work is organised

| Research task | Where to start |
| --- | --- |
| Find prior work and record what was actually read | [Search](docs/ACADEMIC_SEARCH.md) and [document retrieval](docs/DOCUMENT_GATEWAY.md) |
| Challenge a proposed contribution before committing resources | [Advisory review](docs/ADVISORY_REVIEW.md) |
| Check a claim against its sources | [Evidence and independent verification](docs/INTEGRITY_PROTOCOL.md) |
| Track a revision or explain why a question was set aside | [Research memory](knowledge/README.md) |
| Check a phase, request an audit or sign an approval | [Ten phases](docs/LIFECYCLE.md) and [PI commands](docs/USER_GUIDE.md) |

The Python commands work independently. Claude Code adds [13 role definitions](.claude/agents), a [research workflow](.claude/skills/research-cycle/SKILL.md) and local hooks. Review the [settings](.claude/settings.json) before trusting the folder. Other clients can follow [AGENTS.md](AGENTS.md) but may lack the same controls.

## Limits

Validation checks record structure, links, hashes and applicable signatures. It cannot establish scientific truth, novelty or the independence of two people. Inspect original sources and use your own judgement. Keep credentials, restricted papers, personal data and unpublished work out of public Git history. No approval key is enrolled in the distributed copy.
