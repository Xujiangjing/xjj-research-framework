# Advisory screening

Use this path for a PI-requested second opinion on a candidate or a portfolio. It ends with a short recommendation. An open gate, an advisory result and permission to do work are separate. A closed project stays closed. This path never writes a formal decision, triggers an experiment or replaces [the lifecycle](LIFECYCLE.md).

## Start a round

Use `claude --agent research-director` as the main session. Check `/agents` and `/hooks` after restarting. A sample request follows.

> Advisory screening only. Use the registered project and scope I supplied. Compare the candidates under the same criteria. Use existing material only. No new searches, runs, changes to research records or transitions. Return the chair's brief and unresolved dissent.

1. Read the project's scope and run `.venv/bin/python scripts/lab.py gate --project <id>`. If no authorised screening project or scope exists, report the missing input. Do not borrow another project's logs, reopen a closed project or exceed the PI's restrictions.
2. The director is the only writer of advisory files. Use a fresh `exploration/<screening-id>/<candidate-id>/rNN/` per revision. Keep this outside formal artifacts and decision history. Never include credentials, private paths or whole restricted papers. Store the English opening memos verbatim. Keep amendments and dissent separate. Use a new revision for a new question.
3. Default effort per round is at most two candidates, three concurrent opening roles, three to five nearest works per candidate, two decisive passages or full texts first, one evidence request per side and one exchange. The PI can set tighter limits. These are exploration defaults. Frozen coverage obligations still apply during formal work. At a limit, report incomplete evidence and stop.
4. If acquisition is authorised, the literature-reviewer records sources and limitations through the ordinary gateways under the correct project. The citation-tracer checks versions and decisive passages. Keep gateway logs in place. Record connections to prior work, failed access and conflicting evidence. Do not search solely for grounds for rejection or for confirmation. A reviewer's criticism is an attributed opinion. Check the replies and final outcome where available.

## Common input and independent openings

Prepare a file containing just the `brief` object from [the fictional example](advisory-example.json), including its outer key. Include the exact question, revision, resource bounds, each indispensable contribution, the comparator, outcome and permitted source material. Put the same excerpts or a source manifest with version, locator and content digest in `materials`. Recheck external material before dispatch. The command hashes the canonical JSON of the brief only, never follows references.

```bash
.venv/bin/python scripts/advisory.py fingerprint docs/advisory-example.json
.venv/bin/python scripts/advisory.py check docs/advisory-example.json
```

Substitute your own packet path. Send only the common input, digest and role instructions to opening authors. Do not share a completed packet, peer drafts, old verdicts or a desired result. Give each side the same budget. Each opening reports author, role, run ID, brief digest, prior involvement and any exposure. Never invent a missing ID or backfill an acknowledgment after a change.

| Slot | Assignment | Required output |
|---|---|---|
| advocate | research-advocate | Best defensible claim, nearest competitor, missing step, null and reverse outcomes, falsifier and reason to abandon |
| critic | adversarial-reviewer | Smallest claim defeated, matched assumptions and passages, strongest surviving claim, severity and possible repairs |
| technical | theory-researcher or experimental-designer | Quantifiers and a derivation, counterexample or cheapest controlled test separating explanations |
| chair | area-chair, only after verification | Strongest case on each side, dissent, decision-changing uncertainty, one budgeted next action and a reopening condition |

The director runs the project gate and packet commands. Include the scope and gate status in the handoff. The three new profiles can only use Read, Grep and Glob. Existing roles assigned to this exercise return text only. Their formal tools remain available for their other assignments. All acquisition requests go back to authorised literature roles. Do not run a live pilot to settle a disagreement in screening.

## Exchange, verification and conflicts

- Preserve all opening memos before sharing any. Record which roles saw a draft early. Separate runs of the same model may share biases. Treat the separation as procedural. Shared file access does not prove blinding.
- Each side may challenge up to two decisive premises. Share any permitted supplement with everyone. Record accepted corrections, rejected challenges with reasons and unresolved issues in `exchange`. A changed input for an opening requires a new round. Never alter a prior opening.
- Compare author, recorder, verifier, prior designer and chair by actual participation. Use stable identities across roles. A fresh session alone does not cure prior involvement. The director, panel authors, claim author and source recorder cannot verify that claim. The chair cannot have written the design critique, recorded decisive evidence or performed the verification. Reassign conflicts. If impossible, report the panel as incomplete with the specific conflict. Never clear a conflict flag to pass a check.
- An uninvolved qualified verifier checks the exact passages and current dependencies in both directions. In particular, distinguish “not guaranteed” from “will fail” and “no hit” from “novel”. Preserve original claims and corrections. Mark stale or superseded dependencies as non-current and name any decision-changing gap.
- Only after this step, give the chair the complete record including all original memos, conflicts, source limitations, verification outcomes and responses. The director relays the chair's recommendation and dissent without selecting a winner. A round can end without a priority candidate.

## Recommendation rules

| Advice | Evidence needed |
|---|---|
| PRIORITIZE | A specific distinguishing prediction with positive support, a feasible test and a falsifier. Missing search hits do not count. |
| REVISE | A named repair and a reason it would discriminate between the competing explanations. Version any changed question separately. |
| NEEDS_EVIDENCE | Name the missing decisive passage, unresolved fact or contradiction and the cheapest way to resolve it. |
| PARK | Explain the opportunity cost, elementary result or weak contribution and what could reopen this version. |
| COVERED | For every indispensable contribution give a verified section or full-text mapping of assumptions and conclusions, including every bridge in a multi-paper argument. |

A related paper, opinion, inaccessible citation or partial analogy alone cannot establish coverage. Require both sides to distinguish the exact optimum from finite training, inclusion of information from its actual use, and transfer to a new distribution from training behaviour. A strong theory, method or informative empirical finding may justify further work. Avoid automatic venue scores or a requirement to produce a new algorithm.

## Packet and limits of the check

Use [advisory-example.json](advisory-example.json) as the field guide. Use stable author and run IDs. Record the director and prior designers (including the design critic) in the conflict register. For this exercise, use an uninvolved citation-tracer or literature-reviewer as verifier and record their role. This choice leaves formal verifier permissions unchanged. `gaps` contains only decision-changing uncertainties. Other limitations belong in the chair memo. `findings` map the checked premises to the frozen contribution IDs. Supply the author, recorder, verifier, source, version, location, access, verification outcome, current status and reason. A pending finding needs no verifier yet. For direct coverage include `assumption_mapping` and `entails`. A distinguishing finding needs `test` and `falsifier`. Retain the underlying evidence for human inspection.

Run the two commands above on the saved packet. A failed check means incomplete or inconsistent advice. Report the error and retain the original. The offline checker reads one JSON file, checks declared fields and produces no records. It cannot authenticate IDs, inspect proofs, detect missing sources, tell whether an author read another memo, or check an external log. A passing example gives no authorisation. Neither this checker nor the files in `exploration/` participate in `lab.py` gates.

## One-page PI brief

Report in Chinese, linking English memos by candidate and revision.

- What would change scientifically under the best plausible, null and reversed outcomes?
- Which exact step remains open, and what is the strongest objection? Cite evidence IDs and locations.
- What is the recommendation, strongest dissent, unresolved limitation and actual audit status?
- What single next step, cost ceiling, stop rule and reopening condition should the PI consider?

Stop after delivery. If the PI later requests formal work, promote material premises via the existing evidence, claim and independent verification procedures. Never relabel an advisory outcome as an audit. Phase 5 retains its original producer and files, and final question approval remains with the PI. Only the PI or authorised main session launches the required auditors with just project ID and phase.
