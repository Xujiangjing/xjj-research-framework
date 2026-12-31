"""Academic Search Gateway. No test uses the network or the real key; all papers are synthetic."""
import email.utils
import http.server
import json
import pickle
import subprocess
import sys
import threading
import time
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from test_lab import P, lab  # noqa: E402, F401
import academic_search as A  # noqa: E402
import gateway_http as H  # noqa: E402
import gateway_sources as S  # noqa: E402

FAKE = "FAKE-test-key/0123456789+abc"
SCHEMA = json.loads((REPO / "workflows/schemas/search-log.schema.json").read_text())
PAPER = {"paperId": "a" * 40, "title": "Synthetic", "abstract": "Text.", "year": 2020, "authors": [{"name": "A B"}],
         "externalIds": {"DOI": "10.1234/X", "ArXiv": "2001.00001"}, "openAccessPdf": {"url": "https://example.org/x.pdf"}}


@pytest.fixture(autouse=True)
def no_real_key(monkeypatch):
    monkeypatch.delenv("S2_API_KEY", raising=False)


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        assert s > 0
        self.t += s


class Web:
    """Scripted transport. `answers` are (status, headers, body) or exceptions; the last one repeats."""

    def __init__(self, clock, *answers, took=0.1):
        self.clock, self.answers, self.took, self.calls = clock, list(answers), took, []

    def __call__(self, method, url, headers, body):
        self.calls.append(dict(t=self.clock(), method=method, url=url, headers=headers, body=body))
        self.clock.t += self.took
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        status, head, data = a
        if status == 200:
            head = {"content-type": "application/atom+xml" if "arxiv.org" in url else "application/json"} | head
        return status, head, data if isinstance(data, bytes) else json.dumps(data).encode()


def setup(tmp_path, *answers, key=FAKE):
    clock = Clock()
    web = Web(clock, *answers)
    c = H.Client(key and H.Secret(key), home=tmp_path, gate=H.RateGate(tmp_path, clock=clock, sleep=clock.sleep),
                 transport=web, rand=lambda: 0.0)
    return c, web, clock


def ask(c, tmp_path, op="paper", q="arXiv:2001.00001", **kw):
    path, digest, log, papers = A.run(op, q, client=c, home=tmp_path, **kw)
    jsonschema.validate(log, SCHEMA)
    assert json.loads(path.read_text()) == log and H.sha256(path.read_bytes()) == digest
    return log, papers


OK = (200, {}, PAPER)


# ---------- rate limiting ----------
def test_one_interval_covers_all_sources_and_endpoints(tmp_path):
    c, web, _ = setup(tmp_path, (404, {}, {}))
    for src, path in [("s2", "/graph/v1/paper/x"), ("s2", "/recommendations/v1/papers/forpaper/x"), ("openalex", "/works/x"),
                      ("crossref", "/works/x"), ("arxiv", "/api/query"), ("arxiv", "/api/query?b")]:
        with pytest.raises(H.HttpFailure):
            c.fetch(H.make_request(src, path), json.loads, [], 0)
    gaps = [b["t"] - (a["t"] + web.took) for a, b in zip(web.calls, web.calls[1:])]
    assert H.GLOBAL_INTERVAL == 1.2 and all(g >= 1.2 - 1e-6 for g in gaps)
    assert gaps[-1] >= 3.0 - 1e-6  # arXiv terms of use


WORKER = """
import sys, time
sys.path.insert(0, sys.argv[1])
import gateway_http as H
def transport(*a):
    start = time.time(); time.sleep(0.02)
    with open(sys.argv[3], "a") as f: f.write(f"{start} {time.time()}\\n")
    return 404, {}, b"{}"
c = H.Client(H.Secret("FAKE-worker-key"), home=sys.argv[2], gate=H.RateGate(sys.argv[2], interval=0.15), transport=transport)
H.HOSTS["s2"] = H.Host("api.semanticscholar.org", interval=0.15, keyed=True)
H.HOSTS["openalex"] = H.Host("api.openalex.org", interval=0.15)
for i in range(3):
    try: c.fetch(H.make_request(sys.argv[4], f"/{sys.argv[5]}/{i}"), H.json.loads, [], 0)
    except H.HttpFailure: pass
"""


def test_rate_limit_holds_across_processes(tmp_path):
    out = tmp_path / "times"
    ps = [subprocess.Popen([sys.executable, "-c", WORKER, str(REPO / "scripts"), str(tmp_path / "home"), str(out),
                            ("s2", "openalex")[n % 2], str(n)]) for n in range(4)]
    assert [p.wait(timeout=60) for p in ps] == [0] * 4
    spans = sorted(tuple(map(float, ln.split())) for ln in out.read_text().splitlines())
    assert len(spans) == 12
    assert all(b[0] - a[1] >= 0.149 for a, b in zip(spans, spans[1:]))


def test_default_state_is_per_user_not_per_checkout():
    assert REPO not in H.DEFAULT_HOME.parents and H.RateGate().home == H.Client(None).cache.index.parents[1] == H.DEFAULT_HOME


@pytest.mark.parametrize("state", ["{broken", '{"last": null, "source_last": {}, "not_before": {}}',
                                   json.dumps(dict(last=9e12, source_last={"s2": 9e12}, not_before={"s2": 9e12}))])
def test_corrupt_or_future_state_waits_one_interval(tmp_path, state):
    c, web, clock = setup(tmp_path, OK)
    (tmp_path / "rate-state.json").write_text(state)
    t = clock()
    ask(c, tmp_path)
    assert web.calls[0]["t"] == pytest.approx(t + 1.2)


# ---------- caching and deduplication ----------
def test_cache_hit_expiry_refresh_and_tampering(tmp_path):
    c, web, clock = setup(tmp_path, OK)
    first, _ = ask(c, tmp_path)
    second, papers = ask(c, tmp_path)
    a, b = first["sources"][0]["requests"][0], second["sources"][0]["requests"][0]
    assert len(web.calls) == 1 and (a["cache"], b["cache"]) == ("miss", "hit") and papers[0]["title"] == "Synthetic"
    assert a["response_sha256"] == b["response_sha256"] == H.sha256(json.dumps(PAPER).encode())
    assert a["fetched_at"] == b["fetched_at"]
    clock.t += 8 * 86400
    ask(c, tmp_path)
    assert len(web.calls) == 2
    ask(c, tmp_path, refresh=True)
    assert len(web.calls) == 3
    (tmp_path / "cache/bodies" / a["response_sha256"]).write_text("{}")
    ask(c, tmp_path)
    assert len(web.calls) == 4


def test_identical_concurrent_requests_are_sent_once(tmp_path):
    calls = []

    def transport(*a):
        calls.append(a)
        time.sleep(0.05)
        return 200, {"content-type": "application/json"}, json.dumps(PAPER).encode()

    def work():
        c = H.Client(H.Secret(FAKE), home=tmp_path, transport=transport)
        got.append(c.fetch(H.make_request("s2", "/graph/v1/paper/x"), json.loads, [], 60))
    got = []
    ts = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert len(calls) == 1 and got == [PAPER] * 6


def test_failures_and_unparseable_bodies_are_not_cached(tmp_path):
    c, web, _ = setup(tmp_path, (200, {}, b"<html>"), OK)
    log, _ = ask(c, tmp_path)
    assert [r["error"] for r in log["sources"][0]["requests"]] == ["response body could not be parsed", None]
    c, web, _ = setup(tmp_path / "b", (404, {}, {"error": "no"}))
    ask(c, tmp_path)
    ask(c, tmp_path)
    assert len(web.calls) == 2


def test_records_merge_by_identifier_never_by_title():
    a = S.record("s2", "T", [], 2020, None, dict(s2="1", doi="10.1/A"), "u", None)
    b = S.record("arxiv", "T", [], 2020, None, dict(arxiv="2001.00001"), "u", "An abstract")
    bridge = S.record("openalex", "T", [], 2020, None, dict(openalex="W1", doi="10.1/a", arxiv="2001.00001"), "u", None)
    assert S.merge([a, b])[1] == 0
    out, n = S.merge([a, b, bridge])
    assert n == 2 and len(out) == 1
    assert out[0]["ids"] == dict(s2="1", doi="10.1/a", arxiv="2001.00001", openalex="W1")
    assert out[0]["evidence_level"] == "abstract" and out[0]["abstract_source"] == "arxiv"
    assert a["evidence_level"] == "metadata" and len(a["ids"]) == 2  # inputs are not modified


# ---------- failures ----------
def test_backoff_is_exponential_and_bounded(tmp_path):
    c, web, _ = setup(tmp_path, (429, {}, {"message": "slow down"}))
    log, papers = ask(c, tmp_path)
    gaps = [round(b["t"] - a["t"] - web.took, 3) for a, b in zip(web.calls, web.calls[1:])]
    assert gaps == [2, 4, 8, 16, 30] and len(web.calls) == H.MAX_ATTEMPTS
    assert log["outcome"] == "failed" and papers == [] and log["sources"][0]["error"]
    assert [r["http_status"] for r in log["sources"][0]["requests"]] == [429] * 6


def test_retry_after_seconds_date_and_shared_between_agents(tmp_path):
    c, web, clock = setup(tmp_path, (429, {"retry-after": "40"}, {}), OK)
    log, _ = ask(c, tmp_path)
    assert web.calls[1]["t"] - web.calls[0]["t"] == pytest.approx(40.1)
    assert log["sources"][0]["requests"][0]["retry_after_seconds"] == 40
    now = clock()
    assert H.retry_after(email.utils.formatdate(now + 30, usegmt=True), now) == pytest.approx(30, abs=1)
    assert [H.retry_after(v, now) for v in (None, "soon", "nan", "-5", "1e99")] == [None, None, None, 0.0, H.MAX_COOLDOWN]


def test_long_cooldown_fails_fast_for_everyone_but_only_for_that_source(tmp_path):
    c, web, clock = setup(tmp_path, (429, {"retry-after": "7200"}, {}), (200, {}, {"message": {"DOI": "10.1234/x"}}))
    t = clock()
    log, _ = ask(c, tmp_path)
    assert log["outcome"] == "failed" and "next request allowed only at" in log["sources"][0]["error"]
    ask(c, tmp_path, q="10.1234/other")
    assert len(web.calls) == 1 and clock() - t < 10
    assert ask(c, tmp_path, q="10.1234/x", sources=["crossref"])[0]["outcome"] == "ok"


@pytest.mark.parametrize("first", [(500, {}, {}), (503, {}, {}), TimeoutError("t"), ConnectionResetError("r"),
                                   H.http.client.IncompleteRead(b"x")])
def test_transient_failures_are_retried(tmp_path, first):
    c, web, _ = setup(tmp_path, first, OK)
    assert ask(c, tmp_path)[0]["outcome"] == "ok" and len(web.calls) == 2


@pytest.mark.parametrize("status", [400, 401, 403])
def test_permanent_failures_are_not_retried(tmp_path, status):
    c, web, _ = setup(tmp_path, (status, {}, {"message": "Forbidden"}))
    log, _ = ask(c, tmp_path)
    assert len(web.calls) == 1 and log["outcome"] == "failed" and str(status) in log["sources"][0]["error"]


def test_404_is_recorded_as_not_found(tmp_path):
    c, _, _ = setup(tmp_path, (404, {}, {}))
    log, _ = ask(c, tmp_path)
    assert log["outcome"] == "ok" and log["sources"][0]["not_found"] == ["arXiv:2001.00001"]


def test_one_failing_source_gives_a_partial_result(tmp_path):
    c, _, _ = setup(tmp_path, (403, {}, {}), (200, {}, {"message": {"total-results": 1, "items": [{"DOI": "10.1/x", "title": ["T"]}]}}))
    log, papers = ask(c, tmp_path, "search", "q", sources=["s2", "crossref"])
    assert log["outcome"] == "partial" and len(papers) == 1


# ---------- key safety ----------
def test_key_is_sent_only_to_semantic_scholar_and_never_recorded(tmp_path, capsys):
    c, web, _ = setup(tmp_path, OK, (200, {}, {"message": {"DOI": "10.1234/x"}}))
    ask(c, tmp_path)
    ask(c, tmp_path, q="10.1234/x", sources=["crossref"])
    assert web.calls[0]["headers"]["x-api-key"] == FAKE and FAKE not in web.calls[0]["url"]
    assert FAKE not in str(web.calls[1])
    assert A.main(["paper", "arXiv:2001.00001", "--unscoped"], client=c) == 0
    out = capsys.readouterr()
    assert not c.key.found_in(out.out + out.err)
    assert not any(c.key.found_in(f.read_bytes()) for f in tmp_path.rglob("*") if f.is_file())


def test_secret_does_not_leak_through_representation():
    s = H.Secret(FAKE)
    c = H.Client(s)
    assert FAKE not in f"{s} {s!r} {[s]} {vars(c)}" and c.safe(f"x {FAKE} y") == "x [REDACTED] y"
    assert all(s.redact(v) == "[REDACTED]" for v in s.variants())
    with pytest.raises(TypeError):
        pickle.dumps(s)


@pytest.mark.parametrize("bad", ["abc def-ghi-jkl", "abcdefgh\nX-Evil: 1", "schlüssel-123"])
def test_malformed_key_error_does_not_quote_it(bad):
    with pytest.raises(H.GatewayError) as e:
        H.load_key({"S2_API_KEY": bad})
    assert bad not in str(e.value)


def test_key_loading():
    assert H.load_key({"S2_API_KEY": f" {FAKE}\n"}).reveal() == FAKE
    assert H.load_key({}) is None and H.load_key({"S2_API_KEY": " "}) is None


def test_missing_key_sends_nothing(tmp_path):
    c, web, _ = setup(tmp_path, OK, key=None)
    log, _ = ask(c, tmp_path)
    assert not web.calls and "S2_API_KEY is not set" in log["sources"][0]["error"]


def test_exception_text_quoting_the_key_is_dropped(tmp_path):
    c, _, _ = setup(tmp_path, ValueError(f"Invalid header value {FAKE}"))
    log, _ = ask(c, tmp_path)
    assert FAKE not in json.dumps(log) and "ValueError" in log["sources"][0]["requests"][0]["error"]


def test_echoed_key_is_neither_cached_nor_logged(tmp_path):
    c, _, _ = setup(tmp_path, (400, {}, {"message": FAKE}))
    log, _ = ask(c, tmp_path)
    assert log["outcome"] == "failed" and not any(c.key.found_in(f.read_bytes()) for f in tmp_path.rglob("*") if f.is_file())


def test_query_containing_the_key_is_refused_before_sending(tmp_path, capsys):
    c, web, _ = setup(tmp_path, OK)
    assert A.main(["search", f"my {FAKE}", "--unscoped", "--source", "arxiv"], client=c) == 1
    out = capsys.readouterr()
    assert not web.calls and FAKE not in out.out + out.err


def test_redirects_stay_on_host_and_are_rate_limited(tmp_path):
    c, web, _ = setup(tmp_path, (301, {"location": "https://evil.example/x"}, b""))
    assert ask(c, tmp_path)[0]["outcome"] == "failed" and len(web.calls) == 1
    c, web, _ = setup(tmp_path / "b", (301, {"location": "/graph/v1/paper/new"}, b""), OK)
    assert ask(c, tmp_path)[0]["outcome"] == "ok"
    assert web.calls[1]["t"] - web.calls[0]["t"] >= 1.3 - 1e-6


def test_real_transport_does_not_follow_redirects():
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/leak")
            self.end_headers()

        def log_message(self, *a):
            pass
    try:
        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    except PermissionError:
        pytest.skip("the sandbox forbids local servers; CI runs this test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        status, head, _ = H.send("GET", f"http://127.0.0.1:{srv.server_port}/start", {"x-api-key": FAKE}, None)
    finally:
        srv.shutdown()
        srv.server_close()
    assert status == 302 and head["location"] == "/leak" and seen == ["/start"]


def test_scan_secrets_finds_files_and_history(tmp_path):
    def git(*a):
        subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.org", *a], check=True, capture_output=True)
    git("init")
    f = tmp_path / "x.txt"
    f.write_text("clean")
    git("add", ".")
    git("commit", "-m", "a")
    s = H.Secret(FAKE)
    assert A.scan_secrets(s, tmp_path) == []
    f.write_text(FAKE)
    assert A.scan_secrets(s, tmp_path) == ["x.txt"]
    git("commit", "-am", "b")
    f.write_text("clean")
    assert A.scan_secrets(s, tmp_path) == ["(Git history)"]


# ---------- operations ----------
def test_tracing_directions_pagination_and_truncation(tmp_path):
    def page(n, nxt, side):
        return 200, {}, {"offset": 0, "next": nxt, "data": [{side: PAPER | {"paperId": f"{n + i:040x}", "externalIds": None}, "contexts": ["c"]}
                                                            for i in range(2)]}
    c, web, _ = setup(tmp_path, page(0, 2, "citingPaper"), page(2, 4, "citingPaper"))
    log, papers = ask(c, tmp_path, "citations", limit=4)
    assert "/ARXIV:2001.00001/citations?" in web.calls[0]["url"] and "offset=2" in web.calls[1]["url"]
    assert len(papers) == 4 and log["sources"][0]["truncated"] and papers[0]["relation"]["access"] == "snippet"
    c, web, _ = setup(tmp_path / "b", page(0, None, "citedPaper"))
    log, papers = ask(c, tmp_path, "references")
    assert "/references?" in web.calls[0]["url"] and len(papers) == 2 and not log["sources"][0]["truncated"]


def test_withheld_reference_list_is_reported(tmp_path):
    c, _, _ = setup(tmp_path, (200, {}, {"data": None}))
    assert any("withheld" in n for n in ask(c, tmp_path, "references")[0]["sources"][0]["coverage_limitations"])


def test_batch_deduplicates_and_reports_missing(tmp_path):
    c, web, _ = setup(tmp_path, (200, {}, [PAPER, None]))
    log, papers = ask(c, tmp_path, "batch", ["arXiv:2001.00001v2", "https://arxiv.org/abs/2001.00001", "10.1234/missing"])
    assert json.loads(web.calls[0]["body"]) == {"ids": ["ARXIV:2001.00001", "DOI:10.1234/missing"]}
    assert len(papers) == 1 and log["sources"][0]["not_found"] == ["DOI:10.1234/missing"]


def test_search_and_recommend_requests(tmp_path):
    c, web, _ = setup(tmp_path, (200, {}, {"total": 0, "offset": 0}), (200, {}, {"recommendedPapers": [PAPER]}))
    log, _ = ask(c, tmp_path, "search", "chain-of-thought", opts={"year": "2024-"})
    assert "query=chain+of+thought" in web.calls[0]["url"] and "year=2024-" in web.calls[0]["url"]
    assert log["input"]["query"] == "chain-of-thought" and log["sources"][0]["reported_total"] == 0
    assert len(ask(c, tmp_path, "recommend")[1]) == 1 and "/recommendations/v1/papers/forpaper/" in web.calls[1]["url"]


ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/"><o:totalResults>1</o:totalResults>
<entry><id>http://arxiv.org/abs/2001.00001v3</id><title>A
 title</title><summary> Text </summary><published>2020-01-01T00:00:00Z</published><author><name>A B</name></author></entry></feed>"""


def test_arxiv_openalex_and_crossref_records(tmp_path):
    c, web, _ = setup(tmp_path, (200, {}, ATOM))
    p = ask(c, tmp_path, "search", 'proof "hidden state"', sources=["arxiv"])[1][0]
    assert (p["title"], p["ids"], p["arxiv_version"], p["evidence_level"]) == ("A title", {"arxiv": "2001.00001"}, "v3", "abstract")
    assert "all%3Aproof+AND+all%3A%22hidden+state%22" in web.calls[0]["url"]
    w = S.openalex_record({"id": "https://openalex.org/W1", "doi": "https://doi.org/10.48550/arXiv.2001.00001", "title": "T",
                           "abstract_inverted_index": {"b": [1], "a": [0, 2]}})
    assert w["abstract"] == "a b a" and w["ids"] == {"openalex": "W1", "arxiv": "2001.00001"}
    x = S.crossref_record({"DOI": "10.1/X", "title": ["T"], "abstract": "<jats:p>One &amp; two</jats:p>", "issued": {"date-parts": [[None]]}})
    assert x["abstract"] == "One & two" and x["year"] is None and x["ids"] == {"doi": "10.1/x"}


@pytest.mark.parametrize("text,want", [
    ("arXiv:2001.00001v2", ("arxiv", "2001.00001", "v2")), ("https://arxiv.org/pdf/2001.00001v2.pdf", ("arxiv", "2001.00001", "v2")),
    ("10.48550/arXiv.2001.00001", ("arxiv", "2001.00001", None)), ("https://doi.org/10.1/AB", None),
    ("https://doi.org/10.1234/AB", ("doi", "10.1234/ab", None)), ("w12", ("openalex", "W12", None)),
    ("10.1234/../../x", None), ("../secret", None)])
def test_identifiers(text, want):
    if want:
        assert S.parse_id(text) == want
    else:
        with pytest.raises(H.GatewayError):
            S.parse_id(text)


# ---------- evidence level and logs ----------
def test_gateway_never_claims_full_text(tmp_path):
    c, _, _ = setup(tmp_path, OK, (200, {}, PAPER | {"abstract": None}))
    log, papers = ask(c, tmp_path)
    assert papers[0]["evidence_level"] == "abstract" and papers[0]["unread_full_text_url"] and log["full_text_read"] is False
    assert ask(c, tmp_path, q="10.1234/x")[1][0]["evidence_level"] == "metadata"
    assert SCHEMA["properties"]["papers"]["items"]["properties"]["evidence_level"]["enum"] == ["metadata", "abstract"]


def test_archived_and_unknown_projects_are_refused_before_sending(tmp_path, capsys, lab):
    c, web, _ = setup(tmp_path, OK)
    lab.transition(P, "NO-GO", None, "Synthetic closed project", "research-director")
    before = sorted(lab.root.glob("literature/**/*"))
    for project, reason in ((P, "archived"), ("no-such-project", "unknown project")):
        assert A.main(["paper", "arXiv:2001.00001", "--project", project], client=c, root=lab.root) == 1
        assert reason in capsys.readouterr().err
        assert not web.calls and sorted(lab.root.glob("literature/**/*")) == before
