# Research Lifecycle

Generated from `workflows/lifecycle.json` by `scripts/lab.py render-lifecycle`. Do not edit by hand.

## Decisions

- **GO**: Advance exactly one phase; every gate condition must hold.
- **PIVOT**: Return to an earlier permitted phase; reopened gates need new audits and approvals.
- **NO-GO**: Close the project; terminal.
- **BLOCK**: Stay in the current phase and record what is missing.

Legacy `research-agent` decisions map as GO → GO, PIVOT → PIVOT, STOP → NO-GO, HOLD → BLOCK.

## 1. literature-discovery

- Producers: literature-reviewer
- Entry: Project registered with research/{p}/project.json
- Exit: Queries, sources, dates and access limits logged; Closest work compared on question, data, method and residual gap
- Required artifacts: `literature/{p}/search-log.md`, `literature/{p}/literature-matrix.md`
- Required audits: integrity
- Human approvals to leave: none
- Transitions: GO → citation-tracing; PIVOT → not available; NO-GO → closed; BLOCK → literature-discovery

## 2. citation-tracing

- Producers: citation-tracer
- Entry: Literature matrix accepted
- Exit: Backward and forward citations of decisive papers traced, or inaccessibility recorded; Identifiers, titles, venues and claim locations checked on primary records
- Required artifacts: `literature/{p}/citation-trace.md`
- Required audits: integrity
- Human approvals to leave: none
- Transitions: GO → novelty-assessment; PIVOT → literature-discovery; NO-GO → closed; BLOCK → citation-tracing

## 3. novelty-assessment

- Producers: literature-reviewer
- Entry: Citation trace accepted
- Exit: Each indispensable contribution compared with closest prior work; Contribution-removal and ideal-result tests answered; Absence of search hits not presented as proof of novelty
- Required artifacts: `reviews/{p}/novelty-assessment.md`
- Required audits: integrity
- Human approvals to leave: none
- Transitions: GO → hypothesis-generation; PIVOT → literature-discovery, citation-tracing; NO-GO → closed; BLOCK → novelty-assessment

## 4. hypothesis-generation

- Producers: hypothesis-generator
- Entry: Novelty assessment accepted
- Exit: Primary, competing and null hypotheses stated; Each hypothesis has a falsifier
- Required artifacts: `hypotheses/{p}/hypotheses.md`
- Required audits: integrity
- Human approvals to leave: none
- Transitions: GO → adversarial-review; PIVOT → literature-discovery, citation-tracing, novelty-assessment; NO-GO → closed; BLOCK → hypothesis-generation

## 5. adversarial-review

- Producers: adversarial-reviewer
- Entry: Hypotheses accepted
- Exit: Strongest objections and unresolved flaws recorded; One final research question proposed; PI signed FINAL_RESEARCH_QUESTION
- Required artifacts: `reviews/{p}/adversarial-review.md`, `hypotheses/{p}/research-question.md`
- Required audits: integrity
- Human approvals to leave: FINAL_RESEARCH_QUESTION
- Transitions: GO → experimental-design; PIVOT → literature-discovery, citation-tracing, novelty-assessment, hypothesis-generation; NO-GO → closed; BLOCK → adversarial-review

## 6. experimental-design

- Producers: experimental-designer
- Entry: Research question approved by the PI
- Exit: Baselines, controls, splits, primary metric and analysis frozen; GO, stop and inconclusive criteria justified before results exist; Resource declaration complete
- Required artifacts: `experiments/{p}/protocol.md`, `experiments/{p}/pilot-resources.json`
- Required audits: integrity, statistics
- Human approvals to leave: GPU_EXPERIMENT if GPU-intensive, PAID_API if paid
- Transitions: GO → pilot-experiment; PIVOT → novelty-assessment, hypothesis-generation; NO-GO → closed; BLOCK → experimental-design

## 7. pilot-experiment

- Producers: experiment-engineer
- Entry: Protocol accepted; GPU and paid API approvals signed when declared
- Exit: Run executed and logged, including failures; Outcome judged against frozen criteria; Pilot data excluded from the final test set
- Required artifacts: `results/{p}/pilot/report.md`, `results/{p}/pilot/run-manifest.json`, `experiments/{p}/full-protocol.md`, `experiments/{p}/full-resources.json`
- Required audits: integrity, statistics
- Human approvals to leave: GPU_EXPERIMENT if GPU-intensive, PAID_API if paid
- Transitions: GO → full-experiment; PIVOT → novelty-assessment, hypothesis-generation, experimental-design; NO-GO → closed; BLOCK → pilot-experiment

## 8. full-experiment

- Producers: experiment-engineer
- Entry: Pilot met frozen GO criteria; GPU and paid API approvals signed when declared
- Exit: All planned runs reported, including null and failed runs; Deviations labelled exploratory
- Required artifacts: `results/{p}/full/report.md`, `results/{p}/full/run-manifest.json`
- Required audits: integrity, statistics
- Human approvals to leave: none
- Transitions: GO → reproducibility; PIVOT → hypothesis-generation, experimental-design; NO-GO → closed; BLOCK → full-experiment

## 9. reproducibility

- Producers: experiment-engineer
- Entry: Full experiment accepted
- Exit: Clean-environment rerun compared with reported values; Tolerance and discrepancies stated
- Required artifacts: `results/{p}/reproducibility/report.md`, `results/{p}/reproducibility/run-manifest.json`
- Required audits: integrity, reproducibility
- Human approvals to leave: none
- Transitions: GO → paper-writing; PIVOT → experimental-design, full-experiment; NO-GO → closed; BLOCK → reproducibility

## 10. paper-writing

- Producers: literature-reviewer, experiment-engineer
- Entry: Reproducibility accepted
- Exit: Every manuscript claim maps to a claim record; Limitations and negative results included; PI signed PUBLISH_RESEARCH
- Required artifacts: `research/{p}/paper/manuscript.md`, `research/{p}/paper/claim-map.md`
- Required audits: integrity, reproducibility
- Human approvals to leave: PUBLISH_RESEARCH
- Transitions: GO → completed; PIVOT → hypothesis-generation, experimental-design, full-experiment; NO-GO → closed; BLOCK → paper-writing
