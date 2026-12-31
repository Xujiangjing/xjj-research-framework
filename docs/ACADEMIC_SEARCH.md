# Academic Search Gateway

`scripts/academic_search.py` is the only supported route from this lab to scholarly APIs. It uses the Python standard library for networking.

## Commands

```bash
G=".venv/bin/python scripts/academic_search.py"
$G search "proof verification language model" --project <id> --role literature-reviewer --source all --limit 50 --year 2024-
$G paper arXiv:1706.03762 --project <id>
$G citations arXiv:1706.03762 --project <id> --role citation-tracer --source all --limit 200    # forward
$G references arXiv:1706.03762 --project <id> --role citation-tracer --source all --limit 200   # backward
$G recommend arXiv:1706.03762 --project <id>
$G batch arXiv:1706.03762 10.18653/v1/N19-1423 --project <id>
$G search "group calibration" --project <id> --source openreview --venue ICLR.cc/2026/Conference --status rejected
$G review-search "missing baseline group calibration" --project <id> --role adversarial-reviewer
$G reviews "https://openreview.net/forum?id=<forum>" --project <id>    # needs an OpenReview login
$G doctor          # one request per source; prints statuses, never the key
$G scan-secrets    # is the key in any repository file or commit?
```

- `--project` or `--unscoped` is required. `--unscoped` logs outside the repository. Completed and closed projects are archived, so the gateway refuses to log to them.
- `--role` is a declaration, like roles elsewhere in the lab. It is not authenticated.
- `--refresh` ignores the cache; `--max-age-days` changes its age limit (default 7). `--brief` prints one line per paper.
- Write a year range that starts with a dash as `--year=-2015`.
- Exit codes: 0 all sources answered, 3 partial, 1 failed or refused.
- Allow up to 10 minutes per command. Under throttling, one request can take over a minute. If a command is killed, its log is not written; completed responses are cached, so repeat it.

| Operation | s2 | arxiv | openalex | crossref | openreview |
|---|---|---|---|---|---|
| search | yes | yes | yes | yes | yes |
| paper | yes | arXiv ids | DOI, arXiv, W ids | Crossref DOIs | |
| citations, references | yes | | yes | | |
| recommend | yes | | | | |
| batch | yes | arXiv ids | | | |
| reviews | | | | | forum id or URL, with a login |
| review-search | | | | | yes |

The default source is `s2`, or `openreview` for the last two. `--source all` includes OpenReview in `search`.

## The API key

- It is read from `S2_API_KEY` at run time, sent only as a header, and only to `api.semanticscholar.org` over HTTPS. Cross-host redirects are refused, because a redirect would forward the header.
- A query, response, log or cache entry that contains the key is refused. Error text is redacted.
- The hook blocks commands that would print the key or the environment, and any tool call that contains its value. It matches text and is not a sandbox: a process running as you can always read your environment.
- The OpenReview password and token are guarded in the same way, and the user name is redacted from errors. The token goes only to `api2.openreview.net`, is kept in memory and is never written to disk.
- arXiv, OpenAlex, Crossref and OpenReview searches are used without credentials. No email address is sent.

If the key leaks, revoke it with Semantic Scholar. Deleting the text is not enough.

## OpenReview

Only API v2 is queried. Every request, including the login, goes through the gateway. The login is one request that follows no redirect, is not retried and never prompts. An account with a second factor needs `OPENREVIEW_TOKEN`.

**Access.** Search works without an account. Whole threads do not: OpenReview's documentation says that "the API does not serve notes to requests without a token", and anonymous requests get HTTP 403 `ChallengeRequiredError`. Set `OPENREVIEW_USERNAME` and `OPENREVIEW_PASSWORD`, or `OPENREVIEW_TOKEN` (see `USER_GUIDE.md`). Do not try to get around the challenge, and do not rebuild a thread through `review-search`.

**Privacy.** An account can also read non-public notes, such as papers its owner reviews. Every note and field that is not readable by `everyone` is removed before it is hashed, cached, logged or printed. The number removed is reported. The filter fails closed: a note counts as public only if its `readers` is a list that contains `everyone` and it has no `nonreaders`; unknown fields are dropped; a response whose structure is unknown is refused and neither cached nor quoted; and only the name of an OpenReview error is kept, not its text. Raise the number in `FILTER` (`gateway_openreview.py`) whenever the filter changes, so that older cache entries are no longer used.

**What is returned.** `review_notes` holds each note verbatim, with its link, type, signer role, raw rating and confidence, decision, licence, times and hash. Types: `review`, `meta_review`, `decision`, `author_response` (rebuttals and author comments), `comment`, `recommendation`, `ethics_review`, `desk_rejection`, `withdrawal`, `other`. Absent fields are `null` and listed under `missing`; absent parts of a thread are listed in `review_summary.not_public_or_absent`. Unlike abstracts, the text is stored in the log, so that quotes can be checked. OpenReview gives each note a licence, often CC BY 4.0; check it before publishing a log.

**Status.** `accepted`, `rejected`, `withdrawn`, `desk_rejected`, `undecided`, `imported_record` (copied from DBLP or similar, not reviewed there) and `unknown` come from the venue id stored on the paper. A withdrawn paper was not rejected. OpenReview cannot filter by status, so the gateway examines up to 500 ranked matches (or `--limit`, if larger) and says how many.

### Using reviews

1. **Find.** `search --source openreview --status rejected`, then `--status withdrawn`. For themes across papers, `review-search`.
2. **Read** the whole thread with `reviews`, including the author responses. Criticism is often answered or withdrawn there.
3. **Separate** the reasons that a decision, meta-review or desk rejection states (`notes_stating_reasons`) from criticism by individual reviewers. If no note states reasons, write "no public reason", not a guess.
4. **Tabulate** in `literature-matrix.md` or `novelty-assessment.md`:

   | Paper and status | Note link and role | Exact quote | Stated reason or reviewer opinion | Our category (INFERENCE) | Author response | Checked against the literature |
   |---|---|---|---|---|---|---|

5. **Research gap.** An objection raised in several reviews is a lead. Call it a gap only after a search found no later work that answers it, and name that search.
6. **Novelty.** Open every paper that a reviewer names as prior work. If our idea resembles a rejected paper, say what differs and whether its objections apply to us.
7. **Do not** compare or average scores across venues, or treat public rejections as a representative sample: many venues do not publish them.

Record a quote as evidence like this. `lab.py validate` rejects a quote that is not in the named field of the named note:

```json
"identifier": "openreview:<forum>", "url": "https://openreview.net/forum?id=<forum>&noteId=<note>",
"location": "Official review by Reviewer_xxxx, field weaknesses", "access_level": "review",
"review_note": {"id": "<note>", "field": "weaknesses", "quote": "at least 15 characters, word for word"},
"gateway_log": {"path": "literature/my-project/gateway/<file>.json", "sha256": "..."}
```

## Rate limit

One file lock in `~/.cache/xjj-academic-gateway/` covers every process, agent, worktree, source and endpoint of this user. It is held during each request, and the next request starts at least 1.2 seconds after the previous one finished. arXiv requests are also 3 seconds apart, as its terms require, and OpenReview requests 3.2 seconds, because its anonymous search allows 20 per minute.

Check the quota on your own key. The shared interval is 1.2 seconds. Increase it for stricter quotas.

The limit does not cover other machines, other user accounts, or programs that use the key without the gateway.

HTTP 408, 429 and 5xx responses, network errors and unreadable bodies are tried at most 6 times. Waits double from 2 to 30 seconds, plus up to 25% jitter; a longer `Retry-After` wins. The wait is stored with the lock, so all agents respect it. If the next slot is more than 5 minutes away, the call fails at once and says when to retry.

A service may still throttle requests with HTTP 429. Check the recorded status and wait before retrying.

## Limits

| Limit | Value | Constant |
|---|---|---|
| Papers per source, or identifiers per batch | 1000 | `MAX_LIMIT` |
| Requests per gateway call, retries included | 40 | `MAX_CALL_REQUESTS` |
| Requests per UTC day, one source / all sources | 500 / 1500 | `DAILY_PER_SOURCE`, `DAILY_REQUESTS` |
| Pages of one OpenReview thread | 5 of 1000 notes | `MAX_THREAD_PAGES` |
| Response size | 10 MB | `MAX_BODY` |
| Silence / whole exchange | 30 s / 90 s | `TIMEOUT`, `TOTAL_TIMEOUT` |

Requests go only over HTTPS to the five hosts in `HOSTS`. A redirect must stay on the same host, and at most 3 are followed. A successful response must have the expected content type (JSON, or XML from arXiv); otherwise it is refused, logged as an error and not cached. Pagination that does not move forward is an error.

Only the PI may raise a limit. The daily count is kept in `rate-state.json`, which a process of the same user could edit, so the budgets stop mistakes and runaway loops, not a hostile process.

## Cache and deduplication

Only this user can open the cache directory. Entries are separate for each kind of credential, OpenReview account and privacy filter version.

Successful responses are cached in the same directory, outside Git. Bodies are stored by SHA-256, so a refresh does not destroy a response that a log refers to. Identical concurrent requests are sent once.

Records from several sources merge only when they share an identifier. Equal titles do not merge, so a preprint and its published version can appear twice.

## Search logs

Each call writes one file, `literature/<project>/gateway/<time>-<operation>-<random>.json`, checked by `workflows/schemas/search-log.schema.json`. It holds the query, every request with its exact URL and body, times in milliseconds, HTTP status, content type, kind of credential (`auth_scope`), privacy filter, response hash and errors, the identifiers returned, and the coverage limitations, totals and truncation of each source. Abstracts are not stored.

Logs are append-only and are not part of the gate digest, so an auditor can search without making an audit stale. Cite the log path in `search-log.md`, which is.

`response_sha256` is the hash of the stored body, after filtering. `received_sha256` is the hash of what the server sent. It is `null` for requests with an OpenReview login, because it could confirm a guess about private text.

A log shows what was asked and what came back. Repeating the query later can give other results, because indexes and rankings change. The response body behind a hash exists only in the local cache of the machine that fetched it.

## Evidence levels

| Level | Meaning | Supports |
|---|---|---|
| `metadata` | Bibliographic fields only | That the paper exists, and its identity |
| `abstract` | The source returned the abstract text | What the abstract says |
| `sections`, `full_text` | Someone opened the paper and recorded a location | What that location says |
| `review` | One public OpenReview note was returned in full | That its writer said so |
| Verified | The above, plus a current independent verification record | `VERIFIED_FACT` |

For papers, the gateway produces only the first two. `unread_full_text_url` is a link that nobody has opened. Citation contexts are snippets.

Evidence taken from the gateway can name its log:

```json
"access_level": "abstract",
"gateway_log": {"path": "literature/my-project/gateway/<file>.json", "sha256": "..."}
```

`lab.py validate` then checks the hash, that the paper is in the log, and that `access_level` is not higher than the log supports. `metadata` evidence alone cannot support an `AUTHOR_REPORTED` or `VERIFIED_FACT` claim. After reading the paper itself, write a new evidence record with a location and without `gateway_log`.

The validator cannot detect a false `full_text` label on a record without `gateway_log`. That remains the auditor's job.
