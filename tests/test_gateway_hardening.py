"""Limits, privacy and isolation of the gateway. Only a local server is contacted; all data are synthetic."""
import http.server
import json
import threading
import time

import pytest
from test_gateway import FAKE, OK, setup
from test_gateway import PAPER as S2_PAPER
from test_gateway import ask as ask_s2
from test_openreview import F, LOGIN, PAPER, PASSWORD, REVIEW, THREAD, TOKEN, USER, Clock, Web, accepted, ask, client, page, stored

import academic_search as A
import gateway_http as H
import gateway_openreview as OR
import gateway_sources as S


# ---------- transport ----------
@pytest.fixture
def server():
    """A local server; each path shows one way in which a response can go wrong."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path in ("/huge", "/short"):
                self.send_header("Content-Length", str(H.MAX_BODY + 1 if self.path == "/huge" else 100))
            self.end_headers()
            try:
                for _ in range(200 if self.path in ("/slow", "/endless") else 1):
                    self.wfile.write(b"x" * (H.MAX_BODY // 50 if self.path == "/endless" else 10))
                    self.wfile.flush()
                    time.sleep(0.05 if self.path == "/slow" else 0)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    try:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    except PermissionError:
        pytest.skip("the sandbox forbids local servers; CI runs this test")
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def test_transport_limits_total_time_and_size(server):
    assert H.send("GET", server + "/ok", {}, None)[2] == b"x" * 10
    t = time.monotonic()
    with pytest.raises(TimeoutError):  # data keeps arriving, so the idle timeout alone would not stop it
        H.send("GET", server + "/slow", {}, None, total=0.5)
    assert time.monotonic() - t < 3
    for path in ("/huge", "/endless"):
        with pytest.raises(H.GatewayError, match="larger than"):
            H.send("GET", server + path, {}, None)
    with pytest.raises(H.http.client.IncompleteRead):
        H.send("GET", server + "/short", {}, None)


@pytest.mark.parametrize("kind", ["text/html", "", "application/pdf", "text/html; x=application/json"])
def test_wrong_content_type_is_refused_logged_and_not_cached(tmp_path, kind):
    c, web, _ = setup(tmp_path, (200, {"content-type": kind}, S2_PAPER))
    log, papers = ask_s2(c, tmp_path)
    r = log["sources"][0]["requests"][0]
    assert len(web.calls) == 1 and not papers and log["outcome"] == "failed" and "refused a response of type" in r["error"]
    assert r["response_sha256"] is None and r["received_sha256"] and not (tmp_path / "cache").exists()


@pytest.mark.parametrize("url", ["http://api.crossref.org/x", "https://api.crossref.org:8443/x",
                                 "https://api.crossref.org@evil.example/x", "https://127.0.0.1/x"])
def test_every_source_is_limited_to_its_own_https_host(tmp_path, url):
    c, web, _ = setup(tmp_path, OK)
    with pytest.raises(H.GatewayError, match="own host"):
        c.fetch(H.Request("crossref", url), json.loads, [], 0)
    assert not web.calls


@pytest.mark.parametrize("body", [b"<!DOCTYPE x [<!ENTITY a 'b'>]>", b" " * 5000 + b"<!DOCTYPE x>", "<!DOCTYPE x>".encode("utf-16")])
def test_xml_with_a_document_type_is_refused(body):
    with pytest.raises(ValueError, match="document type"):
        S.arxiv_feed(body)


# ---------- budgets ----------
def test_one_call_has_a_request_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "MAX_CALL_REQUESTS", 3)
    c, web, _ = setup(tmp_path, (500, {}, {}))
    log, _ = ask_s2(c, tmp_path)
    assert len(web.calls) == 3 and "budget of 3 requests" in log["sources"][0]["error"]
    ask_s2(c, tmp_path)
    assert len(web.calls) == 6  # the next call has its own budget


def test_daily_budgets_are_shared_and_reset(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "DAILY_PER_SOURCE", 2)
    monkeypatch.setattr(H, "DAILY_REQUESTS", 3)
    c, web, clock = setup(tmp_path, OK, OK, (200, {}, {"message": {"DOI": "10.1234/x"}}), OK)
    for _ in range(2):
        assert ask_s2(c, tmp_path, refresh=True)[0]["outcome"] == "ok"
    other = H.Client(H.Secret(FAKE), home=tmp_path, gate=H.RateGate(tmp_path, clock=clock, sleep=clock.sleep), transport=web)
    assert "daily request budget" in ask_s2(other, tmp_path, refresh=True)[0]["sources"][0]["error"]
    assert ask_s2(other, tmp_path)[0]["outcome"] == "ok"  # the cache costs nothing
    assert ask_s2(c, tmp_path, q="10.1234/x", sources=["crossref"])[0]["outcome"] == "ok"
    assert "daily" in ask_s2(c, tmp_path, q="10.1234/y", sources=["crossref"])[0]["sources"][0]["error"] and len(web.calls) == 3
    clock.t += 86400
    assert ask_s2(c, tmp_path, refresh=True)[0]["outcome"] == "ok"


def test_state_written_before_budgets_existed_still_works(tmp_path):
    c, web, clock = setup(tmp_path, OK)
    t = clock()
    (tmp_path / "rate-state.json").write_text(json.dumps(dict(last=t - 9, source_last={}, not_before={"s2": t + 50})))
    ask_s2(c, tmp_path)
    assert web.calls[0]["t"] >= t + 50


def test_limit_and_batch_size_are_bounded(tmp_path):
    c, web, _ = setup(tmp_path, OK)
    for op, q, kw in (("search", "q", dict(limit=A.MAX_LIMIT + 1)), ("batch", ["10.1/x"] * (A.MAX_LIMIT + 1), {})):
        with pytest.raises(H.GatewayError, match="at most"):
            A.run(op, q, client=c, home=tmp_path, **kw)
    assert not web.calls


@pytest.mark.parametrize("nxt", [0, -5, "2", 1.5])
def test_pagination_must_move_forward(tmp_path, nxt):
    c, web, _ = setup(tmp_path, (200, {}, {"total": 900, "next": nxt, "data": [S2_PAPER]}))
    log, _ = ask_s2(c, tmp_path, "search", "q", limit=500)
    assert len(web.calls) == 1 and "does not move forward" in log["sources"][0]["error"]


def test_thread_pagination_is_bounded(tmp_path):
    def full(n):
        return page(*[REVIEW | dict(id=f"n{n}x{i:05}") for i in range(1000)])
    c, web = client(tmp_path, full(0))
    assert "repeats earlier notes" in ask(c, tmp_path)[0]["sources"][0]["error"] and len(web.calls) == 2
    c, web = client(tmp_path / "b", *[full(n) for n in range(7)])
    log, _ = ask(c, tmp_path / "b")
    assert len(web.calls) == 5 and log["sources"][0]["truncated"]
    assert any("Only the first 5000 notes" in n for n in log["sources"][0]["coverage_limitations"])


def test_removed_notes_still_count_for_the_page_position(tmp_path):
    hidden = [accepted(f"hidden{i:04}") | dict(readers=["A"]) for i in range(60)]
    c, web = client(tmp_path, page(*hidden, *[accepted(f"other{i:05}") for i in range(40)], count=101), page(PAPER, count=101))
    log, papers = ask(c, tmp_path, "search", "q", sources=["openreview"], limit=200)
    assert "offset=100" in web.calls[1]["url"] and len(papers) == 41 and not log["sources"][0]["truncated"]


def test_unavailable_search_is_an_error_not_an_empty_result(tmp_path):
    c, web = client(tmp_path, page(count=0, searchUnavailable=True), page(PAPER, count=1))
    log, _ = ask(c, tmp_path, "search", "q", sources=["openreview"])
    assert log["outcome"] == "failed" and "not an empty result" in log["sources"][0]["error"]
    assert ask(c, tmp_path, "search", "q", sources=["openreview"])[0]["outcome"] == "ok" and len(web.calls) == 2  # not cached


# ---------- OpenReview privacy ----------
@pytest.mark.parametrize("body", [
    b"<html>CONFIDENTIAL", b"[]", b"null", b"", b'{"note": []}', b'{"notes": {"a": "CONFIDENTIAL"}}', b'{"notes": ["CONFIDENTIAL"]}',
    b'{"notes": [], "notes": [{"id": "CONFIDENTIAL"}]}', json.dumps(dict(notes=[PAPER | dict(content="CONFIDENTIAL")])).encode(),
    b"[" * 100000], ids=range(10))
def test_responses_of_unknown_structure_are_refused(tmp_path, body):
    with pytest.raises(H.GatewayError, match="refused"):
        OR.public_only(200, body)
    c, web = client(tmp_path, (200, {}, body))
    log, _ = ask(c, tmp_path)
    r = log["sources"][0]["requests"][0]
    assert len(web.calls) == 1 and log["outcome"] == "failed" and r["error"] and r["received_sha256"] is None
    assert not stored(tmp_path, "CONFIDENTIAL") and not (tmp_path / "cache").exists()


@pytest.mark.parametrize("change", [
    dict(readers="everyone-in-the-committee CONFIDENTIAL"), dict(readers=None), dict(readers=[]), dict(readers={"everyone": 1}),
    dict(readers=["Everyone"]), dict(nonreaders=["~Some_One1"])])
def test_only_an_explicit_public_reader_list_counts(change):
    out = json.loads(OR.public_only(200, json.dumps(dict(notes=[PAPER, REVIEW | change])).encode()))
    assert [n["id"] for n in out["notes"]] == [F] and out["_non_public_removed"] == 1


def test_unknown_and_nested_parts_are_dropped():
    reply = {k: v for k, v in REVIEW.items() if k != "readers"} | dict(content={"x": {"value": "CONFIDENTIAL"}})
    deep = PAPER | dict(details={"replies": [reply]}, forumContent={"x": {"value": "CONFIDENTIAL"}},
                        content=PAPER["content"] | {"list": {"value": [{"readers": ["A"], "value": "CONFIDENTIAL"}, "kept"]}})
    out = OR.public_only(200, json.dumps(dict(notes=[deep], extra="CONFIDENTIAL")).encode())
    data = json.loads(out)
    assert b"CONFIDENTIAL" not in out and data["_unknown_removed"] == 3 and data["_non_public_removed"] == 1
    assert data["notes"][0]["content"]["list"]["value"] == ["kept"]


def test_error_text_of_openreview_is_not_kept(tmp_path):
    c, _ = client(tmp_path, (403, {}, {"name": "ForbiddenError", "message": "CONFIDENTIAL title"}))
    log, _ = ask(c, tmp_path)
    assert "ForbiddenError" in log["sources"][0]["error"] and not stored(tmp_path, "CONFIDENTIAL")
    assert OR.public_only(500, b"CONFIDENTIAL") == OR.public_only(400, b'{"name": "CONFIDENTIAL text"}') == b""


# ---------- login ----------
@pytest.mark.parametrize("answer,want", [
    ((400, {}, {"name": "MfaRequiredError", "message": f"bad {PASSWORD}"}), "OPENREVIEW_TOKEN"),
    ((200, {}, {"mfaPending": True, "mfaMethods": ["totp"]}), "OPENREVIEW_TOKEN"),
    ((307, {"location": "https://evil.example/login"}, b""), "HTTP 307"), ((500, {}, f"<html>{PASSWORD}".encode()), "HTTP 500"),
    ((200, {}, {}), "no usable token"), ((200, {}, {"token": "bad\nvalue-123"}), "no usable token"),
    ((200, {}, b"[1]"), "no usable token"), (ValueError(f"bad header {PASSWORD}"), "network error ValueError")])
def test_login_fails_safely(answer, want):
    web = Web(Clock(), answer)
    with pytest.raises(H.GatewayError, match=want) as e:
        OR.login(USER, PASSWORD, web)
    assert len(web.calls) == 1 and PASSWORD not in str(e.value) and USER not in str(e.value)


def test_login_sends_the_password_once_to_openreview_only():
    web = Web(Clock(), (200, {}, {"token": TOKEN, "user": {}}))
    assert OR.login(USER, PASSWORD, web) == TOKEN
    (call,) = web.calls
    assert call["method"] == "POST" and call["url"] == "https://api2.openreview.net/login" and PASSWORD not in str(call["headers"])
    assert json.loads(call["body"]) == dict(id=USER, password=PASSWORD, expiresIn=None)


# ---------- cache isolation and provenance ----------
def test_threads_are_cached_per_account(tmp_path):
    c, _ = client(tmp_path, page(*THREAD))
    ask(c, tmp_path)
    other = H.Login(H.Secret("other@example.org"), H.Secret(PASSWORD))
    for login, sent, outcome in ((LOGIN, 0, "ok"), (None, 0, "failed"), (other, 1, "ok")):
        again, web = client(tmp_path, page(*THREAD), login=login)
        again.gate.clock.t = c.gate.clock.t
        log, _ = ask(again, tmp_path)
        assert (len(web.calls), log["outcome"]) == (sent, outcome)
        for r in log["sources"][0]["requests"]:
            assert (r["auth_scope"], r["filter"], r["received_sha256"]) == ("account", OR.FILTER, None)
    assert not stored(tmp_path, USER) and not stored(tmp_path, H.sha256(USER.encode()))


def test_cache_is_private_and_old_entries_are_kept_but_unused(tmp_path):
    home = tmp_path / "home"
    (home / "cache/index").mkdir(parents=True)
    home.chmod(0o755)
    c, web, clock = setup(home, OK)
    url = H.make_request("s2", "/graph/v1/paper/ARXIV:2001.00001", {"fields": S.S2_FIELDS}).url
    old = home / "cache/index" / (H.sha256(json.dumps(["GET", url, None]).encode()) + ".json")  # key format of version 1
    text = json.dumps(dict(fetched=clock(), url=url, response_sha256=H.sha256(b"{}")))
    old.write_text(text)
    path, _, log, _ = A.run("paper", "arXiv:2001.00001", client=c, home=home)
    assert web.calls[0]["url"] == url and log["sources"][0]["requests"][0]["cache"] == "miss" and old.read_text() == text
    assert all(d.stat().st_mode & 0o077 == 0 for d in (home, home / "cache/index", home / "cache/bodies", path.parent))


def test_log_records_where_a_response_came_from(tmp_path):
    c, _, _ = setup(tmp_path, OK)
    miss, hit = (ask_s2(c, tmp_path)[0]["sources"][0]["requests"][0] for _ in range(2))
    assert (miss["cache"], hit["cache"]) == ("miss", "hit")
    for r in (miss, hit):
        assert (r["auth_scope"], r["filter"], r["content_type"]) == ("api-key", None, "application/json")
        assert r["received_sha256"] == r["response_sha256"]
