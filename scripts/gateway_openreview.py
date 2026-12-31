"""OpenReview API v2: what a note is, what it says, and which parts of it are public.

Only rules that can be checked against the raw note live here. Nothing is
summarised or inferred: a missing field stays missing and is named as missing.
"""
from __future__ import annotations

import functools
import http.client
import json
import re

from gateway_http import USER_AGENT, GatewayError, Secret, send, sha256

BASE = "https://api2.openreview.net"
FORUM_ID = r"[A-Za-z0-9_-]{6,20}"
# Venues name these fields differently. Raw values are kept, because scales differ too.
RATING = ("rating", "recommendation", "overall_recommendation", "overall_assessment", "overall_rating", "overall_score", "score")
CONFIDENCE = ("confidence", "reviewer_confidence")
DECISION = ("decision", "recommendation")
FILTER = "openreview-public/2"  # raise the number whenever public_only changes
PAGE_KEYS = {"notes", "count", "fromCache", "searchUnavailable"}
NOTE_KEYS = {"id", "forum", "replyto", "number", "domain", "version", "content", "invitations", "parentInvitations", "signatures",
             "readers", "nonreaders", "writers", "license", "externalIds", "cdate", "mdate", "odate", "pdate", "ddate", "tcdate", "tmdate"}
STATUSES = ("accepted", "rejected", "withdrawn", "desk_rejected", "undecided", "imported_record", "unknown")
CAUTION = ("Reviews state the opinion of their writer, not facts about the paper. Reviewer criticism is not the reason for a "
           "rejection: only a decision, meta-review or desk-rejection note can state that. Scales differ between venues. "
           "The notes shown are the current versions; earlier scores are not.")


def value(content, name):
    """Field value; None when it is absent. API v2 wraps values, some imported notes do not."""
    v = (content or {}).get(name)
    return v.get("value") if isinstance(v, dict) else v


def forum_id(text: str) -> str:
    t = text.strip()
    m = re.fullmatch(rf"(?:openreview:)?({FORUM_ID})", t) or \
        re.fullmatch(rf"https?://(?:www\.)?openreview\.net/(?:forum|pdf)\?id=({FORUM_ID})(?:[&#].*)?", t)
    if not m:
        raise GatewayError(f"not an OpenReview forum id or URL: {text!r}")
    return m[1]


def is_public(x) -> bool:
    """Only an explicit list that names `everyone`, with nobody excluded, counts as public."""
    return isinstance(x.get("readers"), list) and "everyone" in x["readers"] and not x.get("nonreaders")


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def public_only(status, body: bytes, forum_content=False) -> bytes:
    """Keep what is known to be public; refuse a response that cannot be understood.

    A logged-in client also receives what its owner may read, such as papers they
    review. That must reach neither the cache, nor a log, nor an agent. Unknown
    parts are dropped. Bodies without private or unknown parts are returned byte
    for byte. Of an error, only its name is kept, because its text could quote
    something private.
    """
    try:
        data = json.loads(body, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        data = None
    if status != 200:
        name = data.get("name") if isinstance(data, dict) else None
        return json.dumps({"name": name}).encode() if isinstance(name, str) and re.fullmatch(r"\w{1,60}", name) else b""
    notes = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(notes, list) or not all(isinstance(n, dict) for n in notes):
        raise GatewayError("refused an OpenReview response whose structure is unknown, because its privacy cannot be checked")
    private = unknown = 0

    def clean(x):
        nonlocal private
        if isinstance(x, dict):
            keep = {k: v for k, v in x.items()
                    if not (isinstance(v, dict) and ("readers" in v or "nonreaders" in v) and not is_public(v))}
            private += len(x) - len(keep)
            return {k: clean(v) for k, v in keep.items()}
        if isinstance(x, list):
            keep = [v for v in x if not (isinstance(v, dict) and ("readers" in v or "nonreaders" in v) and not is_public(v))]
            private += len(x) - len(keep)
            return [clean(v) for v in keep]
        return x
    allowed = NOTE_KEYS | ({"forumContent"} if forum_content else set())
    public = []
    for n in notes:
        if not is_public(n):  # this includes a note that does not say who may read it
            private += 1
            continue
        if not all(isinstance(n.get(k), dict) for k in ("content", "forumContent") if k in n and k in allowed):
            raise GatewayError("refused an OpenReview note whose content has an unknown structure")
        unknown += len(set(n) - allowed)
        public.append({k: clean(v) for k, v in n.items() if k in allowed})
    unknown += len(set(data) - PAGE_KEYS)
    if not private and not unknown:
        return body
    out = {k: v for k, v in data.items() if k in PAGE_KEYS} | {"notes": public, "_non_public_removed": private,
                                                             "_unknown_removed": unknown, "_page_size": len(notes)}
    return json.dumps(out, ensure_ascii=False).encode()


# Search is anonymous, so the paper's content that comes with a reply is what the public sees.
public_search = functools.partial(public_only, forum_content=True)


def status(content, domain=None) -> str:
    """Outcome according to the venue id that OpenReview stores on the paper."""
    vid, venue = value(content, "venueid") or "", value(content, "venue") or ""
    if re.match(r"(dblp\.org|OpenReview\.net)(/|$)", vid, re.I):
        return "imported_record"
    tail = vid.rsplit("/", 1)[-1]
    for pattern, s in ((r"Desk_?Reject", "desk_rejected"), (r"Withdraw", "withdrawn"), (r"Reject", "rejected")):
        if re.match(pattern, tail, re.I):
            return s
    if re.search(r"(^|_)(Submission|Submitted|Under_Review|Decision_Pending)$", tail, re.I):
        return "undecided"
    return "accepted" if vid and vid == domain and not venue.lower().startswith("submitted to") else "unknown"


def role(note) -> str:
    """Role of the signer. Names of people are not kept."""
    s = (note.get("signatures") or [""])[0] or ""
    if s.startswith("~") or "@" in s:
        return "named individual"
    return s.rsplit("/", 1)[-1] or "unknown"


def kind(note) -> tuple[str, str | None]:
    """(type, invitation), from the invitation the note was posted to."""
    names = [i for i in note.get("invitations") or [] if "/-/" in i and not i.endswith("/-/Edit")]
    inv = names[0] if names else None
    name, by_authors = (inv or "").rsplit("/", 1)[-1], role(note) == "Authors"
    if re.search(r"Withdraw", name, re.I):
        return "withdrawal", inv
    if by_authors:
        return ("author_response" if re.search(r"Rebuttal|Comment|Response", name, re.I) else "other"), inv
    for pattern, k in ((r"Rebuttal|Comment|Acknowledge", "comment"), (r"Desk_?Reject", "desk_rejection"), (r"Ethics", "ethics_review"),
                       (r"Meta_?Review", "meta_review"), (r"Decision", "decision"), (r"^(Official_)?Review$", "review"),
                       (r"Recommendation", "recommendation")):
        if re.search(pattern, name, re.I):
            return k, inv
    return "other", inv


def score(content, names) -> dict | None:
    for n in names:
        raw = value(content, n)
        if raw not in (None, "", []):
            m = re.match(r"\s*(-?\d+(?:\.\d+)?)\b", str(raw))
            return dict(field=n, raw=raw, number=float(m[1]) if m else None)
    return None


def fields_sha256(fields) -> str:
    return sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode())


def reply(note) -> dict:
    """One review, response, comment or decision, verbatim, with the link to its source."""
    c = note.get("content") or {}
    k, inv = kind(note)
    fields = {n: v for n in c if (v := value(c, n)) not in (None, "", [])}
    out = dict(id=note["id"], forum=note["forum"], replyto=note.get("replyto"), type=k, invitation=inv, role=role(note),
               url=f"https://openreview.net/forum?id={note['forum']}&noteId={note['id']}", license=note.get("license"),
               created_ms=note.get("tcdate"), modified_ms=note.get("tmdate"), rating=None, confidence=None, decision=None,
               missing=[], fields=fields, content_sha256=fields_sha256(fields))
    if k in ("review", "meta_review", "recommendation"):
        out["rating"], out["confidence"] = score(c, RATING), score(c, CONFIDENCE)
        expected = ("rating", "confidence") if k == "review" else ("rating",)
        out["missing"] = [n for n in expected if out[n] is None]
    if k == "decision":
        out["decision"] = next((str(value(c, n)) for n in DECISION if value(c, n)), None)
        out["missing"] = [] if out["decision"] else ["decision"]
    return out


def states_reasons(r) -> bool:
    """Does this note give the venue's own reasons in words, beyond a bare verdict?"""
    return r["type"] in ("decision", "meta_review", "desk_rejection") and any(
        isinstance(v, str) and len(v.split()) > 5 for v in r["fields"].values())


def summary(paper, replies, removed=0) -> dict:
    """Counts and pointers only. Whoever reads the reasons must quote them."""
    of = {}
    for r in replies:
        of.setdefault(r["type"], []).append(r)
    reasons = [r["id"] for r in replies if states_reasons(r)]
    missing = [name for name, k in (("reviews", "review"), ("author responses", "author_response"),
                                    ("meta-review", "meta_review"), ("decision note", "decision")) if k not in of]
    if not reasons:
        missing.append("stated reasons for the decision")
    return dict(status=(paper or {}).get("status", "unknown"), venue=(paper or {}).get("venue"),
                counts={k: len(v) for k, v in sorted(of.items())},
                ratings=[dict(note=r["id"], role=r["role"], rating=r["rating"] and r["rating"]["raw"],
                              confidence=r["confidence"] and r["confidence"]["raw"]) for r in of.get("review", [])],
                decisions=[dict(note=r["id"], decision=r["decision"]) for r in of.get("decision", [])],
                notes_stating_reasons=reasons, not_public_or_absent=missing, non_public_parts_removed=removed, caution=CAUTION)


def login(username: str, password: str, transport=send) -> str:
    """Return a session token.

    One request through the gateway's own transport: it follows no redirect, which
    could carry the password to another address, and never prompts. The request is
    the one that openreview-py 2.12.0 sends.
    """
    def failed(why, hint=""):
        for secret in (Secret(password), Secret(username)):
            why = secret.redact(why)
        return GatewayError(f"OpenReview login failed ({why[:200]}){hint}")
    second_factor = "; the account needs a second factor, so set OPENREVIEW_TOKEN instead"
    try:
        code, _, body = transport("POST", f"{BASE}/login", {"User-Agent": USER_AGENT, "Accept": "application/json",
                                                           "Content-Type": "application/json"},
                                  json.dumps(dict(id=username, password=password, expiresIn=None)).encode())
    except (OSError, http.client.HTTPException, ValueError) as e:  # its text could quote the request
        raise failed(f"network error {type(getattr(e, 'reason', e)).__name__}") from None
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    data = data if isinstance(data, dict) else {}
    if code != 200:
        name = str(data.get("name") or f"HTTP {code}")
        why = f"{name}: {data['message']}" if data.get("message") else name
        raise failed(why, second_factor if "mfa" in name.lower() else "")
    if data.get("mfaPending"):
        raise failed("second factor required", second_factor)
    token = data.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]{8,}", token):
        raise failed("no usable token was returned")
    return token
