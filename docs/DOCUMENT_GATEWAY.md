# Document Gateway

`scripts/document_gateway.py` downloads one paper or web page at a time, stores it and logs its origin. It uses the Python standard library only. For searches and metadata use the Academic Search Gateway (`ACADEMIC_SEARCH.md`).

See “What research roles may run” in [the user guide](USER_GUIDE.md) before using network commands. Availability depends on each host.

## Commands

Run each command on its own, with no pipe or redirection; otherwise the sandbox keeps it off the network.

```bash
.venv/bin/python scripts/document_gateway.py fetch https://arxiv.org/html/1706.03762 --project <id> --role literature-reviewer
.venv/bin/python scripts/document_gateway.py text <sha256>      # first 400 lines, numbered
.venv/bin/python scripts/document_gateway.py text <sha256> --start 401 --lines 200
.venv/bin/python scripts/document_gateway.py text <sha256> --find "ablation"        # matching lines, with one line around each
```

`fetch` prints the log path, the hash and the stored file, never the content. `--unscoped` logs outside the repository. A stored copy is reused for 30 days unless `--refresh` is given.

## What is refused

- Any address other than `https://` on exactly these hosts: `arxiv.org`, `openreview.net`, `aclanthology.org`, `neurips.cc`, `pmc.ncbi.nlm.nih.gov`, `zenodo.org`. Subdomains, ports and user names are refused. Only the PI may change the list (`HOSTS`).
- API paths on these hosts, and URLs that contain a configured credential.
- A redirect to an address that fails the same checks, and more than 5 redirects.
- A host that resolves to a private, local or reserved address. The connection goes to the address that was checked. System proxies are not used.
- Anything but HTML, PDF and plain text. The declared type and the content must agree. One exception: `zenodo.org` serves PDF files as `application/octet-stream`, so from that host this type is accepted if the content starts with `%PDF-`. The log keeps the declared type. Archives, scripts, compressed responses and unknown character sets are refused.
- More than 20 MB, 30 seconds of silence or 120 seconds in all.
- More than 200 requests per UTC day. Requests share the lock and the total budget of the Academic Search Gateway and are at least 3 seconds apart. Network errors, HTTP 429 and 5xx are tried at most 3 times.

No credential or cookie is sent, so pages that need a login cannot be fetched.

## Storage and logs

Documents are stored as `~/.cache/xjj-academic-gateway/documents/<sha256>.<html|pdf|txt>`, read-only and closed to other users. The hash is checked before each use. They are never executed or unpacked.

Each `fetch` that passes the address checks writes `literature/<project>/documents/<time>-document-<random>.json`, checked by `workflows/schemas/document-log.schema.json`. It holds every request, the final URL, time, type, size and SHA-256, or the reason for a refusal. These logs are append-only and are not part of the gate digest. A log shows that a document was downloaded, not that anyone read it.

## Untrusted text

`text` prints a document between `<untrusted-document-...>` marks with a random name that the document cannot guess. Scripts, comments and text that the page hides with the `hidden` attribute or an inline style are left out and counted, and invisible characters are removed. Text hidden by a style sheet is not detected. The marks help a reader to tell data from instructions; they do not make the text safe to obey.

PDF text is not extracted, because the lab has no approved PDF parser. Prefer the HTML version, or open the stored PDF with the Read tool.
