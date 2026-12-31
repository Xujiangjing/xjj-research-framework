"""How the validator treats gateway logs and the evidence taken from them. Synthetic data only."""
import json
import subprocess

import pytest
from test_gateway import OK, PAPER, setup
from test_lab import P, claim, lab, put, source, verify  # noqa: F401  (lab is a fixture)

import academic_search as A
import lab as L


@pytest.fixture
def logged(lab, tmp_path_factory):  # noqa: F811
    """One abstract-level paper and one metadata-only paper, logged by the real gateway code."""
    home = tmp_path_factory.mktemp("home")
    bare = PAPER | {"paperId": "b" * 40, "abstract": None, "externalIds": {"DOI": "10.1234/bare"}}
    c, _, _ = setup(home, (200, {}, [PAPER, bare]))
    path, digest, _, _ = A.run("batch", ["arXiv:2001.00001", "10.1234/bare"], client=c, project=P, root=lab.root, home=home)
    return lab, dict(path=lab.rel(path), sha256=digest)


def errors(lab, ref, identifier, access):  # noqa: F811
    source(lab, access=access)
    f = lab.root / f"evidence/{P}/sources/EV-0001.json"
    ev = json.loads(f.read_text())
    ev["source"] |= dict(identifier=identifier, gateway_log=ref)
    f.write_text(json.dumps(ev))
    return " ".join(lab.knowledge(P)[3])


@pytest.mark.parametrize("identifier,access,want", [
    ("arXiv:2001.00001v2", "abstract", ""), ("arXiv:2001.00001", "metadata", "beyond bibliographic metadata"),
    ("doi:10.1234/BARE", "abstract", "exceeds what the gateway returned"),
    ("arXiv:2001.00001", "full_text", "exceeds what the gateway returned"),
    ("arXiv:2001.00001", "sections", "exceeds what the gateway returned"),
    ("arXiv:2999.99999", "abstract", "not in the cited gateway log")])
def test_evidence_cannot_exceed_the_log(logged, identifier, access, want):
    lab, ref = logged  # noqa: F811
    got = errors(lab, ref, identifier, access)
    assert want in got and bool(want) == bool(got)


def test_edited_or_foreign_log_is_rejected(logged):
    lab, ref = logged  # noqa: F811
    assert "outside this project's gateway folder" in errors(lab, ref | {"path": "literature/other/gateway/x.json"}, "x", "abstract")
    f = lab.root / ref["path"]
    f.write_text(f.read_text() + " ")
    assert "changed since it was recorded" in errors(lab, ref, "arXiv:2001.00001", "abstract")


def test_logs_are_validated_and_do_not_change_the_gate_digest(lab, tmp_path_factory):  # noqa: F811
    before = lab.gate(P)["digest"]
    home = tmp_path_factory.mktemp("home")
    c, _, _ = setup(home, OK)
    path, _, _, _ = A.run("paper", "arXiv:2001.00001", client=c, project=P, root=lab.root, home=home)
    assert lab.gate(P)["digest"] == before and lab.validate() == []
    log = json.loads(path.read_text())
    path.write_text(json.dumps(log | {"full_text_read": True}))
    assert any("search-log" in e for e in lab.validate())


def test_logs_are_append_only(logged):
    lab, ref = logged  # noqa: F811

    def git(*a):
        subprocess.run(["git", "-C", lab.root, "-c", "user.name=t", "-c", "user.email=t@example.org", *a], check=True, capture_output=True)
    git("init")
    git("add", ".")
    git("commit", "-m", "a")
    put(lab, f"literature/{P}/search-log.md", "notes")
    assert lab.append_only_errors("HEAD") == []
    (lab.root / ref["path"]).unlink()
    assert lab.append_only_errors("HEAD") == [f"append-only record was deleted: {ref['path']}"]


def test_closed_project_cannot_receive_new_logs(lab, tmp_path_factory):  # noqa: F811
    lab.transition(P, "NO-GO", None, "stop", L.PRINCIPAL)
    home = tmp_path_factory.mktemp("home")
    c, web, _ = setup(home, OK)
    with pytest.raises(A.H.GatewayError, match="archived"):
        A.run("paper", "arXiv:2001.00001", client=c, project=P, root=lab.root, home=home)
    assert not web.calls
