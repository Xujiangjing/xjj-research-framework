# Integrity Audit Protocol

## Claim labels

| Label | Meaning | Minimum record |
|---|---|---|
| VERIFIED_FACT | Checked independently at its source | Primary full-text or section evidence, or an experiment artifact, plus a current independent verification |
| AUTHOR_REPORTED | A paper says so; not reproduced | A primary-source evidence record beyond `metadata`. With `review` evidence, the claim must name the writer's role |
| EXPERIMENTAL_OBSERVATION | Seen in our own run | An experiment artifact with a matching hash |
| INFERENCE | Reasoned from other claims | `based_on` claims |
| HYPOTHESIS | Could be false | A falsifier |
| UNVERIFIED | Not checked | None; blocks the gate if material |

A claim is **material** if removing it would change a decision, the contribution or a conclusion. Material claims other than hypotheses need a verification record with outcome `supports`. The verifier may not be the claim's author, the evidence recorder or the Research Director.

Access levels run from `metadata` (the paper exists) and `abstract` to `sections` and `full_text`. For papers, the search gateway provides only the first two. `ACADEMIC_SEARCH.md` defines them.

`review` is separate: an exact quote from one public OpenReview note, checked against its gateway log. It supports only an attributed claim, such as "Reviewer X wrote that ...". It never supports `VERIFIED_FACT`, and it does not show that the reviewer is right.

## Audit procedure

1. The PI, or the main session on the PI's behalf, launches the auditor with only the project id and phase.
2. The auditor reads the artifacts and opens sources itself.
3. The auditor checks source existence and support, labels, exaggeration, missing negative results, protocol deviations, undeclared resources, work claimed but not run, and independence of verifiers.
4. The auditor records PASS or FAIL with `lab.py audit`, listing checks and limitations. It never edits the audited work.
5. The auditor reports to the PI directly.

FAIL is resolved only by changing the work, which creates a new digest, followed by a new audit.

## What a PASS establishes

The tools establish that required files and records exist, match their schemas and hashes, reference each other correctly, declare permitted roles, follow permitted transitions and carry valid PI signatures.

They do **not** establish that a source is real or says what is recorded, that a verifier really read it, that a claim is labelled material when it should be, that an experiment ran as its manifest states, or that a result is novel, correct or important. Those need auditor and PI judgment.
