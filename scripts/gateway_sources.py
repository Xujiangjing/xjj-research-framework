"""Source adapters: build requests and turn responses into one record format.

A record's evidence_level is `metadata` or `abstract`, never more. The gateway
does not read papers, so it cannot produce full-text evidence.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import gateway_openreview as OR
from gateway_http import GatewayError, HttpFailure, iso, make_request

S2_FIELDS = "title,abstract,authors,year,venue,externalIds,url,publicationDate,citationCount,openAccessPdf"
OA_FIELDS = ("id,doi,ids,title,authorships,publication_year,publication_date,primary_location,"
             "best_oa_location,cited_by_count,abstract_inverted_index")
SUPPORT = {
    "search": ("s2", "arxiv", "openalex", "crossref", "openreview"),
    "paper": ("s2", "arxiv", "openalex", "crossref"),
    "citations": ("s2", "openalex"),
    "references": ("s2", "openalex"),
    "recommend": ("s2",),
    "batch": ("s2", "arxiv"),
    "reviews": ("openreview",),
    "review-search": ("openreview",),
}
LIMITATIONS = {
    "s2": ["Index is incomplete and lags publication; abstracts may be missing or withheld by publishers."],
    "arxiv": ["Covers arXiv preprints only; says nothing about peer review or later publication."],
    "openalex": ["Aggregated and machine-matched metadata; abstracts are rebuilt from an inverted index.",
                 "Used without a key: a small free daily budget is shared by everyone on the same IP address."],
    "crossref": ["Publisher-deposited DOI metadata only; most arXiv preprints and many abstracts are absent."],
    "openreview": ["Only OpenReview API v2 is queried; many venues before about 2024 are in API v1 and are missing.",
                   "Each venue decides whether rejected papers, reviews and decisions are public, so what is visible is a biased sample."],
}
OP_LIMITATIONS = {
    ("s2", "search"): ["Relevance search has no query syntax and exposes at most 1000 results; hyphens are sent as spaces."],
    ("s2", "citations"): ["Citation links are machine-extracted; absence of a link is not evidence that no citation exists."],
    ("s2", "references"): ["Reference links are machine-extracted and some publishers withhold them."],
    ("openalex", "citations"): ["Only citations that OpenAlex matched to an indexed work are listed."],
    ("openalex", "references"): ["Only references that OpenAlex matched to an indexed work are listed."],
    ("openreview", "search"): ["Relevance search over any word; totals stop at 10000 and include many loose matches."],
    ("openreview", "review-search"): ["Relevance search over public replies of all kinds; returns single notes, not whole threads.",
                                      "Totals stop at 10000 and include many loose matches."],
    ("s2", "recommend"): ["Recommendations come from an undocumented similarity model over a restricted pool; "
                          "they are leads, not a systematic search."],
}
MAX_THREAD_PAGES = 5  # of 1000 notes each
ARXIV_ID = r"(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})"


@dataclass
class Result:
    """Filled step by step, so a failure on a later page keeps the earlier ones."""
    source: str
    papers: list = field(default_factory=list)
    requests: list = field(default_factory=list)
    reported_total: int | None = None
    truncated: bool = False
    not_found: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    replies: list = field(default_factory=list)  # OpenReview notes below a paper
    summary: dict | None = None                  # OpenReview threads only
    error: str | None = None


# ---------- identifiers ----------
def parse_id(text: str) -> tuple[str, str, str | None]:
    """Return (kind, value, arXiv version). Kinds: arxiv, doi, openalex, s2, other (passed to S2)."""
    t = text.strip()
    if m := re.fullmatch(rf"(?:arxiv:|https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/|(?:https?://(?:dx\.)?doi\.org/|doi:)?"
                         rf"10\.48550/arxiv\.)?({ARXIV_ID})(v\d+)?(?:\.pdf)?", t, re.I):
        return "arxiv", m[1], m[2]
    if m := re.fullmatch(r"(?:doi:|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S+)", t, re.I):
        if not {"..", "."} & set(m[1].split("/")):
            return "doi", m[1].lower(), None
    if m := re.fullmatch(r"(?:openalex:|https?://openalex\.org/)?(W\d+)", t, re.I):
        return "openalex", m[1].upper(), None
    if re.fullmatch(r"[0-9a-f]{40}", t):
        return "s2", t, None
    if re.fullmatch(r"(CorpusId|MAG|ACL|PMID|PMCID):[\w.-]+", t):
        return "other", t, None
    raise GatewayError(f"unrecognised paper identifier: {text!r}")


def s2_id(text: str) -> str:
    kind, v, _ = parse_id(text)
    if kind == "openalex":
        raise GatewayError("s2 does not accept OpenAlex ids; use a DOI or arXiv id")
    return {"arxiv": "ARXIV:", "doi": "DOI:"}.get(kind, "") + v


def _quote(s):
    return urllib.parse.quote(s, safe="/:")


def record(source, title, authors, year, venue, ids, url, abstract, **extra) -> dict:
    abstract = " ".join(abstract.split()) if abstract else None
    ids = {k: str(v) for k, v in ids.items() if v}
    doi = ids.get("doi", "")
    if m := re.fullmatch(rf"10\.48550/arxiv\.({ARXIV_ID})(v\d+)?", doi, re.I):
        ids.setdefault("arxiv", m[1])
        del ids["doi"]
    elif doi:
        ids["doi"] = doi.lower()
    return dict(title=" ".join((title or "").split()) or None, authors=authors, year=year, venue=venue or None, ids=ids, url=url,
                evidence_level="abstract" if abstract else "metadata", abstract=abstract,
                abstract_source=source if abstract else None, sources=[source]) | {k: v for k, v in extra.items() if v is not None}


def _json(body):
    try:
        return json.loads(body)
    except RecursionError as e:
        raise ValueError("nested too deeply") from e


# ---------- Semantic Scholar ----------
def s2_record(p, relation=None) -> dict:
    x = p.get("externalIds") or {}
    return record("s2", p.get("title"), [a.get("name") for a in p.get("authors") or []], p.get("year"), p.get("venue"),
                  dict(s2=p.get("paperId"), doi=x.get("DOI"), arxiv=x.get("ArXiv"), pmid=x.get("PubMed"), acl=x.get("ACL")),
                  p.get("url"), p.get("abstract"), date=p.get("publicationDate"), citation_count=p.get("citationCount"),
                  unread_full_text_url=(p.get("openAccessPdf") or {}).get("url") or None, relation=relation)


def s2(op, q, limit, get, r: Result, opts):
    base = "/graph/v1/paper"
    if op == "paper":
        r.papers.append(s2_record(get(make_request("s2", f"{base}/{_quote(s2_id(q))}", {"fields": S2_FIELDS}), _json)))
    elif op == "batch":
        want = list(dict.fromkeys(s2_id(i) for i in q))
        for i in range(0, len(want), 500):
            ids = want[i:i + 500]
            found = get(make_request("s2", f"{base}/batch", {"fields": S2_FIELDS}, {"ids": ids}), _json)
            if not isinstance(found, list) or len(found) != len(ids):
                raise GatewayError("s2: batch response does not match the request")
            r.papers += [s2_record(p) for p in found if p]
            r.not_found += [w for w, p in zip(ids, found) if not p]
    elif op == "recommend":
        cap = min(limit, 500)
        d = get(make_request("s2", f"/recommendations/v1/papers/forpaper/{_quote(s2_id(q))}",
                             {"fields": S2_FIELDS, "limit": cap, "from": opts.get("pool", "recent")}), _json)
        r.papers += [s2_record(p) for p in d.get("recommendedPapers") or []]
        r.truncated = len(r.papers) >= cap
    else:
        search = op == "search"
        page, ceiling = (100, 1000) if search else (1000, 9999)
        fields, side = S2_FIELDS, {"citations": "citingPaper", "references": "citedPaper"}.get(op)
        if search:
            path, params = f"{base}/search", {"query": re.sub(r"[-\u2010-\u2015]", " ", q), "year": opts.get("year")}
        else:
            path, params = f"{base}/{_quote(s2_id(q))}/{op}", {}
            fields += ",contexts,intents,isInfluential"
        offset, limit = 0, min(limit, ceiling)
        while offset < limit:
            d = get(make_request("s2", path, params | {"fields": fields, "offset": offset, "limit": min(page, limit - offset)}), _json)
            r.reported_total = d.get("total", r.reported_total)
            if d.get("data") is None and not (search and d.get("total") == 0):
                r.notes.append("The source returned no list for this paper (possibly withheld by the publisher).")
            for x in d.get("data") or []:
                rel = dict(contexts=x.get("contexts") or [], intents=x.get("intents") or [],
                           influential=x.get("isInfluential"), access="snippet") if side else None
                r.papers.append(s2_record((x.get(side) or {}) if side else x, rel))
            if d.get("next") is None:
                return
            if not isinstance(d["next"], int) or d["next"] <= offset:
                raise GatewayError("s2: the next page does not move forward")
            offset = d["next"]
        r.truncated = True


# ---------- arXiv ----------
ATOM = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom",
        "o": "http://a9.com/-/spec/opensearch/1.1/"}


def arxiv_feed(body: bytes):
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body or b"\0" in body:  # a zero byte means UTF-16, which could hide either
        raise ValueError("unexpected document type")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ValueError("bad XML") from e
    if root.tag != f"{{{ATOM['a']}}}feed":
        raise ValueError("not an Atom feed")
    out = []
    for e in root.findall("a:entry", ATOM):
        def get(tag, e=e):
            return e.findtext(tag, None, ATOM)
        m = re.search(rf"/abs/({ARXIV_ID})(v\d+)?$", get("a:id") or "")
        if not m:
            raise GatewayError(f"arxiv: {' '.join((get('a:summary') or 'error entry').split())[:200]}")
        out.append(record("arxiv", get("a:title"), [a.findtext("a:name", None, ATOM) for a in e.findall("a:author", ATOM)],
                          int(get("a:published")[:4]), get("x:journal_ref"), dict(arxiv=m[1], doi=get("x:doi")),
                          f"https://arxiv.org/abs/{m[1]}{m[2] or ''}", get("a:summary"), date=get("a:published")[:10],
                          arxiv_version=m[2], unread_full_text_url=f"https://arxiv.org/pdf/{m[1]}{m[2] or ''}"))
    return int(root.findtext("o:totalResults", "0", ATOM)), out


def arxiv_query(q: str) -> str:
    """Pass arXiv syntax through; otherwise require every word or quoted phrase."""
    if re.search(r"\b(ti|au|abs|co|jr|cat|rn|all|submittedDate):", q):
        return q
    return " AND ".join(f"all:{t}" for t in re.findall(r'"[^"]+"|[^\s"]+', q))


def arxiv(op, q, limit, get, r: Result, opts):
    if op == "search":
        offset = 0
        while offset < limit:
            n = min(100, limit - offset)
            r.reported_total, found = get(make_request("arxiv", "/api/query", dict(
                search_query=arxiv_query(q), start=offset, max_results=n, sortBy="relevance")), arxiv_feed)
            r.papers += found
            offset += n
            if offset >= r.reported_total:
                return
            if not found:
                r.notes.append("arXiv returned an empty page before the reported total was reached.")
                break
        r.truncated = True
        return
    want = {}
    for i in q if op == "batch" else [q]:
        kind, v, version = parse_id(i)
        if kind != "arxiv":
            raise GatewayError(f"arxiv only accepts arXiv ids, not {i!r}")
        want[v + (version or "")] = v
    ids = list(want)
    for i in range(0, len(ids), 100):
        part = ids[i:i + 100]
        _, found = get(make_request("arxiv", "/api/query", dict(id_list=",".join(part), max_results=len(part))), arxiv_feed)
        have = {p["ids"]["arxiv"] for p in found}
        r.papers += found
        r.not_found += [f"arXiv:{w}" for w in part if want[w] not in have]


# ---------- OpenAlex ----------
def openalex_record(w) -> dict:
    inv = w.get("abstract_inverted_index") or {}
    words = sorted((i, t) for t, at in inv.items() for i in at)
    loc, oa = w.get("primary_location") or {}, w.get("best_oa_location") or {}
    arx = re.search(rf"arxiv\.org/(?:abs|pdf)/({ARXIV_ID})", f"{loc.get('landing_page_url')} {oa.get('landing_page_url')}")
    return record("openalex", w.get("title"), [(a.get("author") or {}).get("display_name") for a in w.get("authorships") or []],
                  w.get("publication_year"), (loc.get("source") or {}).get("display_name"),
                  dict(openalex=(w.get("id") or "").rsplit("/", 1)[-1], doi=(w.get("doi") or "").removeprefix("https://doi.org/"),
                       arxiv=arx and arx[1]), w.get("id"), " ".join(t for _, t in words), date=w.get("publication_date"),
                  citation_count=w.get("cited_by_count"), unread_full_text_url=oa.get("pdf_url"))


def openalex_path(q):
    kind, v, _ = parse_id(q)
    if kind not in ("arxiv", "doi", "openalex"):
        raise GatewayError("openalex accepts DOIs, arXiv ids and OpenAlex ids")
    return "/works/" + _quote({"arxiv": "doi:10.48550/arxiv.", "doi": "doi:"}.get(kind, "") + v)


def openalex(op, q, limit, get, r: Result, opts):
    if op == "paper":
        r.papers.append(openalex_record(get(make_request("openalex", openalex_path(q), {"select": OA_FIELDS}), _json)))
        return
    if op == "search":
        params = {"search": q, "filter": f"publication_year:{opts['year']}" if opts.get("year") else None}
    else:
        wid = parse_id(q)[1] if parse_id(q)[0] == "openalex" else \
            get(make_request("openalex", openalex_path(q), {"select": "id"}), _json)["id"].rsplit("/", 1)[-1]
        params = {"filter": f"{'cites' if op == 'citations' else 'cited_by'}:{wid}"}
    # The page size stays fixed: page numbers only line up when it does not change.
    page, size, limit = 1, min(100, limit), min(limit, 10000)
    while len(r.papers) < limit:
        d = get(make_request("openalex", "/works", params | {"select": OA_FIELDS, "per-page": size, "page": page}), _json)
        r.reported_total = d["meta"]["count"]
        r.papers += [openalex_record(w) for w in d["results"]]
        if page * size >= r.reported_total or not d["results"]:
            break
        page += 1
    del r.papers[limit:]
    r.truncated = len(r.papers) < r.reported_total


# ---------- Crossref ----------
def crossref_record(m) -> dict:
    date = ((m.get("issued") or {}).get("date-parts") or [[None]])[0] or [None]
    abstract = html.unescape(re.sub(r"<[^>]+>", " ", m.get("abstract") or ""))
    return record("crossref", (m.get("title") or [None])[0],
                  [" ".join(filter(None, (a.get("given"), a.get("family")))) or a.get("name") for a in m.get("author") or []],
                  date[0], (m.get("container-title") or [None])[0], dict(doi=m.get("DOI")), m.get("URL"), abstract,
                  record_type=m.get("type"), citation_count=m.get("is-referenced-by-count"))


def crossref(op, q, limit, get, r: Result, opts):
    if op == "paper":
        kind, v, _ = parse_id(q)
        if kind != "doi":
            raise GatewayError("crossref only accepts DOIs registered with Crossref (arXiv DOIs are not)")
        r.papers.append(crossref_record(get(make_request("crossref", "/works/" + urllib.parse.quote(v, safe="")), _json)["message"]))
        return
    offset, limit = 0, min(limit, 10000)
    flt = None
    if y := opts.get("year"):
        a, _, b = y.partition("-")
        b = b if "-" in y else a
        flt = ",".join(filter(None, (a and f"from-pub-date:{a}", b and f"until-pub-date:{b}")))
    while offset < limit:
        n = min(100, limit - offset)
        m = get(make_request("crossref", "/works", {"query.bibliographic": q, "rows": n, "offset": offset, "filter": flt}), _json)["message"]
        r.reported_total = m["total-results"]
        r.papers += [crossref_record(x) for x in m["items"]]
        offset += n
        if offset >= r.reported_total or not m["items"]:
            break
    r.truncated = len(r.papers) < r.reported_total


# ---------- OpenReview ----------
def openreview_record(forum, content, domain, date_ms=None) -> dict:
    def get(name):
        return OR.value(content, name)
    links = f"{get('html') or ''} {get('pdf') or ''}"
    arx = re.search(rf"(?:arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)({ARXIV_ID})", links, re.I)
    doi = re.search(r"doi\.org/(10\.\d{4,9}/\S+)", links)
    pdf = get("pdf") or None
    return record("openreview", get("title"), get("authors") or [], int(iso(date_ms / 1000)[:4]) if date_ms else None,
                  get("venue"), dict(openreview=forum, arxiv=arx and arx[1], doi=doi and doi[1]),
                  f"https://openreview.net/forum?id={forum}", get("abstract"), status=OR.status(content, domain),
                  venue_id=get("venueid"),
                  unread_full_text_url=f"https://openreview.net{pdf}" if pdf and pdf.startswith("/") else pdf)


def openreview_thread(q, get, r: Result):
    forum, size, removed, notes = OR.forum_id(q), 1000, 0, []
    for page in range(MAX_THREAD_PAGES):
        d = get(make_request("openreview", "/notes", dict(forum=forum, limit=size, offset=page * size),
                             login=True, clean=OR.public_only, filter=OR.FILTER), _json)
        if page and d["notes"] and {n["id"] for n in d["notes"]} <= {n["id"] for n in notes}:
            raise GatewayError("openreview: the next page repeats earlier notes")
        notes += d["notes"]
        removed += d.get("_non_public_removed", 0)
        if d.get("_page_size", len(d["notes"])) < size:
            break
    else:
        r.truncated = True
        r.notes.append(f"Only the first {MAX_THREAD_PAGES * size} notes were read, so a part named as absent may exist.")
    notes = [n for n in notes if not n.get("ddate")]  # ddate marks a deleted note
    root = next((n for n in notes if n["id"] == forum), None)
    if root:
        r.papers.append(openreview_record(forum, root.get("content"), root.get("domain"), root.get("pdate") or root.get("tcdate")))
    else:
        r.not_found.append(forum)
    r.replies += sorted((OR.reply(n) for n in notes if n["id"] != forum), key=lambda x: x["created_ms"] or 0)
    r.reported_total = len(r.papers)
    r.summary = OR.summary(r.papers[0] if r.papers else None, r.replies, removed)
    if removed:
        r.notes.append(f"{removed} parts that the account may read but the public may not were removed before caching and logging.")


def _openreview_search(body):
    d = _json(body)
    if d.get("searchUnavailable"):  # raised while parsing, so that the response is not cached
        raise GatewayError("openreview: the search service says that it is unavailable; this is not an empty result")
    return d


def openreview(op, q, limit, get, r: Result, opts):
    if op == "reviews":
        return openreview_thread(q, get, r)
    # Search is open to everyone. No credential is sent, so nothing private can come back.
    replies, want = op == "review-search", opts.get("status")
    hits, seen, offset, full = r.replies if replies else r.papers, set(), 0, False
    ceiling = max(limit, 500) if want else limit
    while offset < ceiling and not full:
        d = get(make_request("openreview", "/notes/search", dict(
            term=q, type="terms", content="all", source="reply" if replies else "forum", group=opts.get("venue", "all"),
            limit=100 if want else min(100, limit - offset), offset=offset),
                             clean=OR.public_search, filter=OR.FILTER), _openreview_search)
        r.reported_total = d["count"]
        for n in d["notes"]:
            if len(hits) >= limit:
                full = True
                break
            offset += 1
            # For a reply, tcdate is the date of the reply, so the paper's year stays unknown.
            p = openreview_record(n["forum"], n.get("forumContent") if replies else n.get("content"), n.get("domain"),
                                  None if replies else n.get("pdate") or n.get("tcdate"))
            if want and p["status"] != want:
                continue
            if replies:
                hits.append(OR.reply(n))
            if n["forum"] not in seen:
                seen.add(n["forum"])
                r.papers.append(p)
        size = d.get("_page_size", len(d["notes"]))
        if not full:
            offset += size - len(d["notes"])  # notes that the filter removed
        if not size or offset >= r.reported_total:
            break
    r.truncated = offset < (r.reported_total or 0)
    if want:
        r.notes.append(f"OpenReview cannot filter by outcome; {offset} of {r.reported_total} ranked matches were examined here.")


ADAPTERS = {"s2": s2, "arxiv": arxiv, "openalex": openalex, "crossref": crossref, "openreview": openreview}


def run_source(source, op, q, limit, client, max_age, refresh, opts) -> Result:
    r = Result(source)

    def get(req, parse):
        return client.fetch(req, parse, r.requests, max_age, refresh)
    try:
        ADAPTERS[source](op, q, limit, get, r, opts)
    except HttpFailure as e:
        if e.status == 404 and op != "search":
            r.not_found.append(q if isinstance(q, str) else ", ".join(q))
        else:
            r.error = client.safe(e)
    except GatewayError as e:
        r.error = client.safe(e)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        r.error = f"{source}: response has an unexpected structure ({type(e).__name__})"
    r.notes = LIMITATIONS[source] + OP_LIMITATIONS.get((source, op), []) + r.notes
    if opts.get("year") and source == "arxiv" and op == "search":
        r.notes.append("The --year filter is not applied by arXiv; use submittedDate:[...] in the query.")
    if opts.get("year") and source == "openreview":
        r.notes.append("The --year filter is not applied by OpenReview; use --venue, for example ICLR.cc/2025/Conference.")
    if r.truncated:
        r.notes.append(f"Truncated: {len(r.papers)} records retrieved, source reports {r.reported_total or 'more'}.")
    if r.error:
        r.notes.append("The source failed; its results are missing or incomplete.")
    return r


# ---------- deduplication ----------
def merge(papers: list[dict]) -> tuple[list[dict], int]:
    """Merge records that share an identifier. Equal titles alone never merge."""
    groups, owner = [], {}
    for p in papers:
        keys = set(p["ids"].items())
        hits = sorted({id(owner[k]): owner[k] for k in keys if k in owner}.values(), key=lambda g: g["n"])
        g = hits[0] if hits else dict(n=len(groups), members=[], keys=set())
        if not hits:
            groups.append(g)
        for other in hits[1:]:  # this record links two groups
            g["members"] += other["members"]
            g["keys"] |= other["keys"]
            other["members"] = []
        g["members"].append(p)
        g["keys"] |= keys
        owner.update(dict.fromkeys(g["keys"], g))
    out = []
    for g in groups:
        if not g["members"]:
            continue
        m = dict(g["members"][0])
        m["ids"] = dict(m["ids"])
        for o in g["members"][1:]:
            m["ids"] = o["ids"] | m["ids"]
            m["sources"] = sorted(set(m["sources"]) | set(o["sources"]))
            if not m["abstract"] and o["abstract"]:
                m.update(abstract=o["abstract"], abstract_source=o["abstract_source"], evidence_level="abstract")
            for k, v in o.items():
                if m.get(k) in (None, []):
                    m[k] = v
        out.append(m)
    return out, len(papers) - len(out)
