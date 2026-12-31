"""OpenReview source. No test uses the network or real credentials; all papers and reviews are synthetic."""
import json
import subprocess
from pathlib import Path

import jsonschema
import pytest
from test_gateway import SCHEMA, Clock, Web
from test_lab import P, claim, lab, source  # noqa: F401  (lab is a fixture)

import academic_search as A
import gateway_http as H
import gateway_openreview as OR

REPO = Path(__file__).resolve().parent.parent
V, F = "Venue.cc/2025/Conference", "forumAAAA1"
TOKEN, PASSWORD, USER = "FAKE-token-0123456789", "FAKE-password-xyz", "someone@example.org"
LOGIN = H.Login(H.Secret(USER), H.Secret(PASSWORD))


def note(nid, inv, content, by="Reviewer_abcd", **kw):
    return dict(id=nid, forum=F, replyto=F, invitations=[f"{V}/Submission1/-/{inv}", f"{V}/-/Edit"], domain=V, readers=["everyone"],
                signatures=[f"{V}/Submission1/{by}"], tcdate=1_730_000_000_000, tmdate=1_730_000_000_001, license="CC BY 4.0",
                content={k: {"value": v} for k, v in content.items()}) | kw


PAPER = note(F, "Submission", dict(title="Synthetic", abstract="Text.", authors=["A B"], venue="Submitted to Venue 2025",
                                   venueid=f"{V}/Rejected_Submission", pdf="/pdf/x.pdf"), "Authors", replyto=None)
WEAK = "The central comparison  lacks\nany tuned baseline."
REVIEW = note("review0001", "Official_Review", dict(rating="3: reject", confidence=4, weaknesses=WEAK))
BARE = note("review0002", "Official_Review", dict(summary="No scores here."))
REBUTTAL = note("rebuttal01", "Official_Comment", dict(comment="We added a baseline."), "Authors")
META = note("metareview", "Meta_Review", dict(metareview="Reviewers agree that the evidence is not sufficient."), "Area_Chair_x")
DECISION = note("decision01", "Decision", dict(decision="Reject"), "Program_Chairs")
THREAD = [PAPER, REVIEW, BARE, REBUTTAL, META, DECISION]


def accepted(nid):
    return PAPER | dict(id=nid, forum=nid, content=PAPER["content"] | {"venueid": {"value": V}, "venue": {"value": "Venue 2025 Poster"}})


def client(home, *answers, login=LOGIN, get_token=lambda u, p: TOKEN):
    clock = Clock()
    web = Web(clock, *answers)
    return H.Client(None, home=home, gate=H.RateGate(home, clock=clock, sleep=clock.sleep), transport=web, rand=lambda: 0.0,
                    login=login, get_token=get_token), web


def ask(c, home, op="reviews", q=F, **kw):
    _, _, log, papers = A.run(op, q, client=c, home=home, **kw)
    jsonschema.validate(log, SCHEMA)
    return log, papers


def page(*notes, **kw):
    return 200, {}, dict(notes=list(notes)) | kw


def stored(home, text):
    return any(text.encode() in f.read_bytes() for f in home.rglob("*") if f.is_file())


# ---------- threads ----------
def test_thread_has_every_part_with_its_source_link(tmp_path):
    c, web = client(tmp_path, page(*THREAD))
    log, papers = ask(c, tmp_path, q=f"https://openreview.net/forum?id={F}&noteId=review0001")
    n = {x["id"]: x for x in log["review_notes"]}
    assert {k: v["type"] for k, v in n.items()} == dict(review0001="review", review0002="review", rebuttal01="author_response",
                                                        metareview="meta_review", decision01="decision")
    assert n["review0001"]["rating"] == dict(field="rating", raw="3: reject", number=3.0) and n["review0001"]["confidence"]["raw"] == 4
    assert n["review0001"]["fields"]["weaknesses"] == WEAK and n["decision01"]["decision"] == "Reject"
    assert all(x["url"] == f"https://openreview.net/forum?id={F}&noteId={k}" for k, x in n.items())
    assert papers[0]["status"] == log["papers"][0]["status"] == "rejected"
    # A bare "Reject" states no reasons; the meta-review does. Reviews are never offered as the venue's reasons.
    assert log["review_summary"]["notes_stating_reasons"] == ["metareview"] and not log["review_summary"]["not_public_or_absent"]
    assert web.calls[0]["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_missing_parts_are_named_not_filled_in(tmp_path):
    log, _ = ask(client(tmp_path, page(PAPER, BARE))[0], tmp_path)
    r = log["review_notes"][0]
    assert r["rating"] is None and r["confidence"] is None and r["missing"] == ["rating", "confidence"]
    assert log["review_summary"]["not_public_or_absent"] == ["author responses", "meta-review", "decision note",
                                                             "stated reasons for the decision"]


def test_unknown_forum_is_not_found(tmp_path):
    log, papers = ask(client(tmp_path, page())[0], tmp_path)
    assert papers == [] and log["sources"][0]["not_found"] == [F] and log["review_summary"]["status"] == "unknown"


def test_what_only_the_account_may_read_is_never_stored(tmp_path):
    secret = note("private001", "Official_Comment", dict(comment="CONFIDENTIAL"), readers=[f"{V}/Program_Chairs"])
    undeclared = {k: v for k, v in note("private002", "Decision", dict(decision="CONFIDENTIAL")).items() if k != "readers"}
    partly = note("review0003", "Official_Review", dict(rating=5, confidence=3))
    partly["content"]["to_chairs"] = dict(value="CONFIDENTIAL", readers=[f"{V}/Program_Chairs"])
    log, _ = ask(client(tmp_path, page(PAPER, secret, undeclared, partly))[0], tmp_path)
    assert [n["id"] for n in log["review_notes"]] == ["review0003"] and log["review_summary"]["non_public_parts_removed"] == 3
    assert not stored(tmp_path, "CONFIDENTIAL")
    hidden = PAPER | dict(readers=[f"{V}/Submission1/Authors"])
    log, papers = ask(client(tmp_path / "b", page(hidden))[0], tmp_path / "b")
    assert papers == [] and log["sources"][0]["not_found"]


def test_public_bodies_are_kept_byte_for_byte():
    body = json.dumps(dict(notes=THREAD), indent=3).encode()
    assert OR.public_only(200, body) == body


# ---------- login ----------
def test_no_login_sends_nothing(tmp_path):
    c, web = client(tmp_path, page(*THREAD), login=None)
    log, _ = ask(c, tmp_path)
    assert not web.calls and "OPENREVIEW_USERNAME" in log["sources"][0]["error"]


def test_challenge_is_reported_not_retried(tmp_path):
    c, web = client(tmp_path, (403, {}, {"name": "ChallengeRequiredError"}))
    log, _ = ask(c, tmp_path)
    assert len(web.calls) == 1 and "ChallengeRequiredError" in log["sources"][0]["error"]


def test_login_is_rate_limited_and_happens_once(tmp_path):
    at = []
    c, web = client(tmp_path, page(*THREAD), get_token=lambda u, p: at.append((c.gate.clock(), u, p)) or TOKEN)
    ask(c, tmp_path)
    ask(c, tmp_path, refresh=True)
    assert [a[1:] for a in at] == [(USER, PASSWORD)] and len(web.calls) == 2
    assert web.calls[0]["t"] - at[0][0] >= 3.2 - 1e-6 and web.calls[1]["t"] - web.calls[0]["t"] >= 3.2 - 1e-6


def test_throttling_is_retried(tmp_path):
    c, web = client(tmp_path, (429, {"retry-after": "20"}, {}), page(*THREAD))
    assert ask(c, tmp_path)[0]["outcome"] == "ok" and web.calls[1]["t"] - web.calls[0]["t"] >= 20


def test_credentials_never_reach_disk_or_output(tmp_path, capsys):
    c, _ = client(tmp_path, page(*THREAD))
    assert A.main(["reviews", F, "--unscoped"], client=c) == 0
    out = capsys.readouterr()
    assert not any(s in out.out + out.err or stored(tmp_path, s) for s in (TOKEN, PASSWORD, USER))
    assert PASSWORD not in repr(LOGIN) and c.safe(f"{PASSWORD} {USER}") == "[REDACTED] [REDACTED]"
    with pytest.raises(H.GatewayError):
        A.run("review-search", PASSWORD, client=c, home=tmp_path)


def test_login_settings():
    assert H.load_login({}) is None
    assert H.load_login({"OPENREVIEW_TOKEN": "Bearer abcdefgh1"}).token.reveal() == "abcdefgh1"
    with pytest.raises(H.GatewayError, match="together"):
        H.load_login({"OPENREVIEW_USERNAME": "x"})


# ---------- search ----------
def test_search_filters_by_outcome_and_sends_no_credential(tmp_path):
    c, web = client(tmp_path, page(accepted("forumBBBB2"), PAPER, count=2))
    log, papers = ask(c, tmp_path, "search", "q", sources=["openreview"], opts=dict(status="rejected", venue=V))
    assert [p["ids"]["openreview"] for p in papers] == [F] and "Authorization" not in web.calls[0]["headers"]
    assert any("2 of 2 ranked matches" in n for n in log["sources"][0]["coverage_limitations"]) and not log["sources"][0]["truncated"]
    with pytest.raises(H.GatewayError, match="only with"):
        A.run("search", "q", client=c, home=tmp_path, opts=dict(status="rejected"))


def test_filtered_search_reads_on_and_reports_truncation(tmp_path):
    others = [accepted(f"other{i:05}") for i in range(100)]
    c, web = client(tmp_path, page(*others, count=300), page(PAPER, *others[:99], count=300))
    log, papers = ask(c, tmp_path, "search", "q", sources=["openreview"], limit=1, opts=dict(status="rejected"))
    assert len(papers) == 1 and "offset=100" in web.calls[1]["url"] and log["sources"][0]["truncated"]


def test_review_search_returns_replies_with_their_papers(tmp_path):
    c, web = client(tmp_path, page(*[r | dict(forumContent=PAPER["content"]) for r in (REVIEW, BARE)], count=2))
    log, papers = ask(c, tmp_path, "review-search", "baseline")
    assert "source=reply" in web.calls[0]["url"] and len(log["review_notes"]) == 2 and len(papers) == 1
    assert papers[0]["status"] == "rejected" and papers[0]["year"] is None and log["review_summary"] is None


# ---------- interpretation ----------
@pytest.mark.parametrize("vid,venue,want", [
    (V, "Venue 2025 Poster", "accepted"), (V, "Submitted to Venue 2025", "unknown"), (f"{V}/Rejected_Submission", "", "rejected"),
    (f"{V}/Withdrawn_Submission", "", "withdrawn"), (f"{V}/Desk_Rejected_Submission", "", "desk_rejected"), (f"{V}/Submission", "", "undecided"),
    ("dblp.org/conf/X/2019", "X 2019", "imported_record"), (None, None, "unknown"), ("Else/Where", "", "unknown")])
def test_status(vid, venue, want):
    assert OR.status(dict(venueid={"value": vid}, venue={"value": venue}), V) == want


@pytest.mark.parametrize("inv,by,want", [
    ("Rebuttal", "Authors", "author_response"), ("Rebuttal_Comment", "Reviewer_a", "comment"), ("Official_Comment", "Reviewer_a", "comment"),
    ("Ethics_Review", "Ethics_Reviewer_a", "ethics_review"), ("Withdrawal", "Authors", "withdrawal"), ("Review", "Reviewer_a", "review"),
    ("Desk_Rejection", "Program_Chairs", "desk_rejection"), ("Something_New", "Reviewer_a", "other")])
def test_note_types(inv, by, want):
    assert OR.kind(note("x", inv, {}, by))[0] == want


def test_names_of_commenters_are_not_kept():
    assert OR.reply(note("x", "Public_Comment", {}, signatures=["~Some_Person1"]))["role"] == "named individual"


# ---------- quoted reviews in evidence ----------
@pytest.fixture
def quoted(lab, tmp_path_factory):  # noqa: F811
    home = tmp_path_factory.mktemp("home")
    path, digest, _, _ = A.run("reviews", F, client=client(home, page(*THREAD))[0], project=P, root=lab.root, home=home)

    def check(access="review", ref=("review0001", "weaknesses", "lacks any tuned baseline"), **kw):
        source(lab, access=access)
        f = lab.root / f"evidence/{P}/sources/EV-0001.json"
        ev = json.loads(f.read_text())
        ev["source"] |= dict(identifier=f"openreview:{F}", url=f"https://openreview.net/forum?id={F}&noteId=review0001",
                             gateway_log=dict(path=lab.rel(path), sha256=digest)) | kw
        if ref:
            ev["source"]["review_note"] = dict(zip(("id", "field", "quote"), ref))
        f.write_text(json.dumps(ev))
        return " ".join(e for e in lab.knowledge(P)[3] if "EV-0001" in e)
    return check


def test_real_quotes_pass_and_invented_ones_fail(quoted):
    assert quoted() == "" and quoted(ref=("review0001", "rating", "3: reject")) == ""
    assert "quote is not in field" in quoted(ref=("review0001", "weaknesses", "The paper is not novel at all"))
    assert "quote is not in field" in quoted(ref=("review0001", "summary", "lacks any tuned baseline"))
    assert "quote is not in field" in quoted(ref=("review0001", "weaknesses", "baseline"))
    assert "not in the cited gateway log" in quoted(ref=("reviewXXXX", "weaknesses", "lacks any tuned baseline"))
    assert "own link" in quoted(url=f"https://openreview.net/forum?id={F}")


def test_review_evidence_needs_a_log_and_a_quote_and_proves_no_fact(quoted, lab):  # noqa: F811
    assert quoted(ref=None) and quoted(access="full_text", ref=None)  # a note link cannot be passed off as the paper
    quoted()
    claim(lab, label="VERIFIED_FACT")
    assert any("VERIFIED_FACT needs primary full-text" in e for e in lab.knowledge(P)[3])


# ---------- environment ----------
def test_session_hook_activates_the_project_environment(tmp_path):
    root = tmp_path / "it's here"
    (root / ".venv/bin").mkdir(parents=True)
    py = root / ".venv/bin/python"
    py.write_text("#!/bin/sh\necho project\n")
    py.chmod(0o755)
    env_file, hook = tmp_path / "env", REPO / ".claude/hooks/activate_venv.sh"
    env = dict(PATH="/usr/bin:/bin", CLAUDE_PROJECT_DIR=str(root), CLAUDE_ENV_FILE=str(env_file))
    subprocess.run(["sh", hook], env=env, check=True)
    # Sourcing twice must not lengthen PATH.
    out = subprocess.run(["sh", "-c", f'. "{env_file}"; . "{env_file}"; python; echo "$PATH"'], env=env, capture_output=True, text=True).stdout
    assert out == f"project\n{root}/.venv/bin:/usr/bin:/bin\n"
    out = subprocess.run(["sh", hook], env=env | {"CLAUDE_PROJECT_DIR": str(tmp_path)}, capture_output=True, text=True, check=True).stdout
    assert "no .venv" in out
    hooks = json.loads((REPO / ".claude/settings.json").read_text())["hooks"]
    assert "activate_venv.sh" in json.dumps(hooks["SessionStart"]) and "guard.py" in json.dumps(hooks["PreToolUse"])
