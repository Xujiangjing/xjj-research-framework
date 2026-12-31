# Research memory

Use memory when resuming work, comparing hypotheses or preparing a handoff. Search the original claim ledger immediately. Optional cards capture a reason to change course, a reusable method or an unresolved question. There is no index to rebuild, no model call and no change to project gates.

## Find the last useful result

Run from the repository root. For example, the coordinator can search for a phrase, restrict the source project, or inspect past versions.

```bash
.venv/bin/python scripts/memory.py search "group error"
.venv/bin/python scripts/memory.py search "rare group" --project demo --limit 10
.venv/bin/python scripts/memory.py search "VERIFIED_FACT" --all-versions
.venv/bin/python scripts/memory.py check
```

- Search uses a case-insensitive substring. The project option filters results. It does not isolate files. Card validation can read other projects and their sources, so use only where those reads are permitted. It covers registered projects in this checkout only. A missing hit can reflect different wording, another branch, incomplete indexing of the literature or missing files. It says nothing about novelty.
- Results are JSON lines. Read the source at `path` and check the cited passages. IDs are project-qualified because `CL-0001` may occur in many projects. Claims keep their original labels. `SUPPORTED` means current independent support for the labelled statement and its declared premises. A verified report about a paper remains an author report. `RECHECK` covers unsupported, uncertain or outdated premises. A superseded claim is hidden by default.
- Cards appear first, newest first. A card with successors is hidden unless `--all-versions` is set. Each branch tip remains visible. Look at the full history before repeating abandoned work. To follow a tip back to its origin, run `.venv/bin/python scripts/memory.py history <card-id>`. To find an older outcome search for its status with `--all-versions`.
- A card is always advisory. `SOURCES_SUPPORTED` applies only to the listed claims. `NO_SOURCES` denotes an unsourced proposal or judgement. Neither an outcome label nor matching hashes demonstrate entailment, replication or an audit pass. Review original dates, versions and contrary evidence. Do not quote generated summaries as primary sources.

## One small record per material change

The director acts as curator. When the PI has authorised a note, draft a single JSON object in `exploration/<project>/<candidate>/draft.json`. Use one object from [the fictional sequence](../docs/memory-example.json) as a shape reference. Never copy its IDs, times or judgements into real history.

1. Reuse the existing hypothesis-generator to refine a question and the experimental-designer to propose a discriminating observation. They return text to the coordinator. During M1 screening, only the coordinator looks up previous work. Give both opening sides the same permitted sources without previous verdicts. Do not append a card within a sealed review.
2. Search first. Give a revision a new global lowercase ID and link `previous` to the prior card in the same project. Its UTC time must be later. A fork may have multiple successors. Use `null` for an initial hypothesis or insight. A predecessor is context only. Explicitly list all premises relied on now in `refs`, including retained ones. A removed premise and the reason for removal belong in `change`.
3. Record the real author or role and run identifier in `author`, a UTC `created_at`, originating registered `project`, narrow `text` and `scope`, searchable `tags` and source claims such as `["project-id:CL-0001"]`. Use original IDs across projects. Never import the original project's approvals. If an idea becomes material, create and verify the relevant evidence under the receiving project's usual rules.
4. Run `.venv/bin/python scripts/memory.py check --draft exploration/<project>/<candidate>/draft.json`. Resolve warnings for the draft before relying on it. Check meaning, permissions, privacy and source completeness manually. The director may write the reviewed object once as `knowledge/cards/<id>.json`. Run `check` again. Committed cards are append-only. Do not use local paths, secrets or restricted text.
5. At handoff, identify the surviving claim, one observation that would change the recommendation, its cost cap and the stopping rule. Do not generate cards for routine checks.

| Kind | Additional fields and purpose |
|---|---|
| `insight` | `boundary` and `open_question`. Link at least one claim. Tag a theory, method, mechanism, contradiction or empirical result. |
| `hypothesis` | `alternative`, `prediction` and `falsifier`. Explain in `change` which premise or target changed. |
| `outcome` | `status`, `reason`, `survives` and `reopen`. Identify the earlier card. Distinguish a failed run from a failed hypothesis. |
| `plan` | Link directly to a hypothesis and include its references. Specify `baseline`, `contrast`, `measure`, `falsifier`, `exploration_split`, `reserved_split`, positive integer `minutes`, `stop` and `next_if_null`. |

## Interpret a setback narrowly

| Outcome | Meaning for this version |
|---|---|
| PARKED | Other work currently has higher priority. Name a trigger for reconsideration. |
| INCONCLUSIVE | Available evidence cannot resolve a specific question. |
| INFEASIBLE | A named resource or measurement constraint blocks this design. |
| LOW_IMPACT | Explain why the best plausible result would change little. |
| SUPERSEDED | Identify the replacement and what it changes. |
| DUPLICATED | Map every indispensable contribution to prior work and state the assumptions. Cite independently supported primary passages. Abstracts and reviews alone cannot suffice. |
| REFUTED | Identify an actual counterexample or observation contradicting the scoped prediction. Check assumptions, uncertainty and competing explanations. |

For the last two outcomes the draft checker requires current references and at least one eligible fact or observation. Duplication specifically requires a verified primary section or full text. The checker cannot judge whether a cited fact really settles the question. If uncertain, use INCONCLUSIVE. Stored cards remain readable when a reference is superseded. A RECHECK warning preserves the historical judgement without endorsing it today. No status reopens or closes a project.

## Separate exploration and confirmation

A plan is a proposal only. In the plan scope state compute, cost and data limits. Use the smallest comparison separating the hypotheses. Stop at the stated ceiling even if results are ambiguous. An exploratory pilot requires the existing formal pilot phase, protocol, resource records and authorisations. No memory command executes code from cards.

For a permitted run, keep the original data, split identifiers, hashes, seeds, command, commit, environment, costs and output hashes in the ordinary experiment records and manifest. Record all tuning, deviations and failures. Link observations through original experimental claims. Report exploratory findings descriptively. Before confirmation, freeze criteria, metrics and analysis. Verify disjoint data and no leakage by content and lineage. Different split names alone cannot establish independence. Never promote pilot data to the final test.

The CLI validates declared structure and source links. It does not authenticate authors, enforce client permissions, search other branches or check unrecorded dependencies. Follow [the integrity protocol](../docs/INTEGRITY_PROTOCOL.md) for formal work.
