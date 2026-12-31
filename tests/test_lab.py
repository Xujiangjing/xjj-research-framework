"""Valid and deliberately invalid research artifacts. All data here is synthetic."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import lab as L  # noqa: E402

P, T = "demo", "2026-01-01T00:00:00Z"
AUD = {"integrity": "research-integrity-auditor", "statistics": "statistics-reviewer",
       "reproducibility": "reproducibility-auditor"}


def put(lab, rel, data):
    f = lab.root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(data if isinstance(data, str) else json.dumps(data))
    return rel


def claim(lab, cid="CL-0001", label="AUTHOR_REPORTED", ev=("EV-0001",), **kw):
    return put(lab, f"evidence/{P}/claims/{cid}.json", dict(
        id=cid, project=P, text="Synthetic claim", label=label, material=True, author_role="literature-reviewer",
        created_at=T, evidence_ids=list(ev), based_on=[]) | kw)


def source(lab, eid="EV-0001", access="full_text"):
    return put(lab, f"evidence/{P}/sources/{eid}.json", dict(
        id=eid, project=P, kind="primary_source", recorded_by="literature-reviewer", recorded_at=T,
        source=dict(title="Synthetic", identifier="test:1", url="https://example.org/1", location="Sec. 1",
                    access_level=access, statement="Synthetic")))


def verify(lab, cid="CL-0001", by="citation-tracer", outcome="supports"):
    claims, ev, _, _ = lab.knowledge(P)
    c = claims[cid]
    put(lab, f"evidence/{P}/verifications/{cid}-{by}.json", dict(
        claim_id=cid, claim_sha256=c["_sha"], project=P, verified_by=by, verified_at=T, method="read", outcome=outcome,
        evidence=[dict(id=i, sha256=ev[i]["_sha"]) for i in c["evidence_ids"]]))


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.delenv("RESEARCH_PI_KEY_FINGERPRINT", raising=False)
    shutil.copytree(REPO / "workflows", tmp_path / "workflows")
    (tmp_path / "workflows/allowed_signers").write_text("# none\n")
    x = L.Lab(tmp_path)
    put(x, f"research/{P}/project.json", dict(id=P, title="Demo", created_at=T, legacy_records=[]))
    source(x)
    claim(x)
    verify(x)
    return x


@pytest.fixture
def key(lab, tmp_path_factory):
    k = tmp_path_factory.mktemp("key") / "pi"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", k], check=True)
    pub = k.with_suffix(".pub").read_text().split()
    (lab.root / "workflows/allowed_signers").write_text(
        f'principal-investigator namespaces="{L.NAMESPACE}" {pub[0]} {pub[1]}\n')
    return k


def sign(lab, key, rel, namespace=L.NAMESPACE):
    subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", key, "-n", namespace, lab.root / rel],
                   check=True, capture_output=True)


def resources(stage, **kw):
    return dict(project=P, gpu_intensive=False, estimated_gpu_hours=0, paid_api=False, estimated_paid=0,
                currency="GBP", rationale="CPU only") | kw


def artifacts(lab):
    """Create valid artifacts for the current phase."""
    phase = lab.replay(P)[0]
    for a in lab.phases[phase]["required_artifacts"]:
        a = a.replace("{p}", P)
        if a.endswith("resources.json"):
            put(lab, a, resources(a))
        elif a.endswith("run-manifest.json"):
            out = put(lab, a.replace("run-manifest.json", "out.txt"), "raw output")
            put(lab, a, dict(project=P, status="completed", command="true", git_commit="abc", seeds=[0], started_at=T,
                             finished_at=T, environment="test", actual_gpu_hours=0, actual_paid=0,
                             outputs=[dict(path=out, sha256=lab.sha(out))]))
        else:
            put(lab, a, "# Synthetic artifact\n")
    return phase


def audit(lab, kind="integrity", verdict="PASS", role=None):
    return lab.add_audit(P, kind, role or AUD[kind], verdict, ["checked"], [] if verdict == "PASS" else ["bad"], ["synthetic"])


def go(lab, **kw):
    return lab.transition(P, "GO", kw.get("to"), "test", kw.get("by", "research-director"))


def advance(lab, key=None):
    phase = artifacts(lab)
    for k in lab.phases[phase]["required_audits"]:
        audit(lab, k)
    for t in lab.needed_approvals(P, phase)[0]:
        sign(lab, key, lab.request_approval(P, t, "test", 0, 0, "GBP"))
    go(lab)
    return phase


def advance_to(lab, phase, key=None):
    while lab.replay(P)[0] != phase:
        advance(lab, key)


def edit(lab, rel, **changes):
    f = lab.root / rel
    f.write_text(json.dumps(json.loads(f.read_text()) | changes))


# ---------- valid paths ----------
def test_schemas_are_valid():
    for f in (REPO / "workflows/schemas").glob("*.json"):
        jsonschema.Draft202012Validator.check_schema(json.loads(f.read_text()))


def test_full_lifecycle_with_signed_approvals(lab, key):
    seen = []
    while lab.replay(P)[0] != "completed":
        seen.append(advance(lab, key))
    assert seen == lab.order and lab.validate() == []


def test_repository_records_and_lifecycle_doc_are_current():
    real = L.Lab(REPO)
    assert real.validate() == []
    assert (REPO / "docs/LIFECYCLE.md").read_text() == real.lifecycle_markdown()


# ---------- missing or unsupported evidence ----------
def test_missing_evidence_record(lab):
    claim(lab, ev=["EV-9999"])
    assert any("evidence record does not exist" in e for e in lab.validate())


def test_no_material_claims_is_not_a_pass(lab):
    claim(lab, material=False)
    artifacts(lab)
    with pytest.raises(L.LabError, match="no material claim"):
        audit(lab)


@pytest.mark.parametrize("access,verified,msg", [
    ("abstract", True, "needs primary full-text"), ("full_text", False, "no current independent verification")])
def test_verified_fact_without_required_records(lab, access, verified, msg):
    shutil.rmtree(lab.root / f"evidence/{P}/verifications")
    source(lab, access=access)
    claim(lab, label="VERIFIED_FACT")
    if verified:
        verify(lab)
    assert any(msg in e for e in lab.validate())


def test_verified_fact_with_no_evidence(lab):
    claim(lab, label="VERIFIED_FACT", ev=[])
    assert any("VERIFIED_FACT needs" in e for e in lab.validate())


@pytest.mark.parametrize("by,outcome", [("literature-reviewer", "supports"), ("research-director", "supports"),
                                        ("citation-tracer", "partially_supports")])
def test_invalid_verification_is_rejected(lab, by, outcome):
    shutil.rmtree(lab.root / f"evidence/{P}/verifications")
    verify(lab, by=by, outcome=outcome)
    assert any("lacks a current independent verification" in e for e in lab.material_claim_errors(P))


def test_verification_goes_stale_when_evidence_changes(lab):
    edit(lab, f"evidence/{P}/sources/EV-0001.json", recorded_at="2026-02-02T00:00:00Z")
    assert any("lacks a current" in e for e in lab.material_claim_errors(P))


@pytest.mark.parametrize("label,kw,msg", [
    ("EXPERIMENTAL_OBSERVATION", {}, "needs an experiment_artifact"),
    ("INFERENCE", {}, "based_on"), ("HYPOTHESIS", {}, "falsifier"),
    ("INFERENCE", {"based_on": ["CL-0001"]}, "circular")])
def test_label_rules(lab, label, kw, msg):
    claim(lab, label=label, **kw)
    assert any(msg in e for e in lab.validate())


def test_material_unverified_claim_blocks_gate(lab):
    claim(lab, "CL-0002", label="UNVERIFIED", ev=[])
    artifacts(lab)
    assert any("still UNVERIFIED" in e for e in lab.gate(P)["errors"])


def test_experiment_artifact_hash_mismatch(lab):
    put(lab, "results/demo/x.txt", "real")
    put(lab, f"evidence/{P}/sources/EV-0002.json", dict(
        id="EV-0002", project=P, kind="experiment_artifact", recorded_by="experiment-engineer", recorded_at=T,
        artifact=dict(path="results/demo/x.txt", sha256="0" * 64)))
    assert any("artifact changed" in e for e in lab.validate())


# ---------- artifacts and audits ----------
@pytest.mark.parametrize("content", [None, "  ", "TEMPLATE_PLACEHOLDER"])
def test_missing_or_empty_artifact(lab, content):
    artifacts(lab)
    f = lab.root / f"literature/{P}/search-log.md"
    f.unlink() if content is None else f.write_text(content)
    with pytest.raises(L.LabError, match="required artifact"):
        go(lab)


def test_missing_audit(lab):
    artifacts(lab)
    with pytest.raises(L.LabError, match="integrity audit is missing"):
        go(lab)


@pytest.mark.parametrize("change", ["artifact", "new_claim"])
def test_stale_audit(lab, change):
    artifacts(lab)
    audit(lab)
    if change == "artifact":
        put(lab, f"literature/{P}/search-log.md", "edited after audit")
    else:
        claim(lab, "CL-0002", material=False)
    with pytest.raises(L.LabError, match="integrity audit is stale"):
        go(lab)


def test_fail_audit_is_not_outvoted_by_pass(lab):
    artifacts(lab)
    audit(lab, verdict="FAIL")
    audit(lab)
    with pytest.raises(L.LabError, match="verdict is FAIL"):
        go(lab)


def test_director_cannot_issue_or_forge_integrity_audit(lab):
    artifacts(lab)
    with pytest.raises(L.LabError, match="may only be issued by"):
        audit(lab, role="research-director")
    edit(lab, audit(lab), auditor_role="research-director")
    with pytest.raises(L.LabError, match="independent role"):
        go(lab)


def test_audit_with_rewritten_digest_is_rejected(lab):
    artifacts(lab)
    rel = audit(lab)
    put(lab, f"literature/{P}/search-log.md", "edited")
    edit(lab, rel, gate_digest=lab.gate(P)["digest"])
    with pytest.raises(L.LabError, match="subject does not match"):
        go(lab)


def test_audit_cannot_pass_while_checks_fail(lab):
    with pytest.raises(L.LabError, match="cannot record PASS"):
        audit(lab)


# ---------- transitions and history ----------
def test_cannot_skip_a_phase(lab):
    artifacts(lab)
    audit(lab)
    with pytest.raises(L.LabError, match="unauthorized transition"):
        go(lab, to="pilot-experiment")


def test_unauthorized_requester(lab):
    artifacts(lab)
    audit(lab)
    with pytest.raises(L.LabError, match="only the research-director"):
        go(lab, by="experiment-engineer")


def test_hand_written_transition_is_rejected(lab):
    put(lab, f"decisions/{P}/0001-GO.json", dict(
        sequence=1, project=P, decision="GO", from_phase="literature-discovery", to_phase="citation-tracing",
        previous="genesis", requested_by="research-director", created_at=T, rationale="skip the gate",
        gate_digest="0" * 64, subject=[], audits=[], approvals=[]))
    errs = " ".join(lab.validate())
    assert "integrity audit is missing" in errs and "did not cover required artifact" in errs


def test_hand_written_phase_jump_is_rejected(lab):
    advance(lab)
    edit(lab, f"decisions/{P}/0001-GO.json", to_phase="full-experiment")
    assert any("unauthorized transition" in e for e in lab.validate())


def test_edited_history_breaks_the_chain(lab):
    advance(lab)
    advance(lab)
    edit(lab, f"decisions/{P}/0001-GO.json", rationale="rewritten")
    assert any("hash chain is broken" in e for e in lab.validate())


@pytest.mark.parametrize("target", ["artifact", "audit"])
def test_records_are_frozen_after_gate(lab, target):
    advance(lab)
    if target == "artifact":
        put(lab, f"literature/{P}/search-log.md", "quiet edit")
    else:
        edit(lab, lab.files(f"audits/{P}/*.json")[0], checks=["rewritten"])
    assert any("changed after its gate passed" in e for e in lab.validate())


def test_pivot_reopens_gates_and_old_audits_do_not_count(lab):
    advance_to(lab, "novelty-assessment")
    lab.transition(P, "PIVOT", "literature-discovery", "closest work covers the claim", "research-director")
    assert lab.replay(P)[0] == "literature-discovery"
    with pytest.raises(L.LabError, match="integrity audit is stale"):
        go(lab)
    advance(lab)
    assert lab.validate() == []


def test_block_keeps_phase_and_no_go_is_terminal(lab):
    lab.transition(P, "BLOCK", None, "source inaccessible", "research-director")
    assert lab.replay(P)[0] == "literature-discovery"
    lab.transition(P, "NO-GO", None, "already solved", "research-director")
    with pytest.raises(L.LabError, match="unauthorized transition"):
        lab.transition(P, "PIVOT", "literature-discovery", "undo", "research-director")


# ---------- human approval ----------
def at_question(lab, key):
    advance_to(lab, "adversarial-review", key)
    artifacts(lab)
    audit(lab)
    return lab.request_approval(P, "FINAL_RESEARCH_QUESTION", "question v1", 0, 0, "GBP")


def test_unsigned_approval_is_rejected(lab, key):
    at_question(lab, key)
    with pytest.raises(L.LabError, match="not signed by the Principal"):
        go(lab)


@pytest.mark.parametrize("attack", ["other_key", "wrong_namespace", "edited_after_signing"])
def test_forged_approval_is_rejected(lab, key, tmp_path_factory, attack):
    rel = at_question(lab, key)
    k = key
    if attack == "other_key":
        k = tmp_path_factory.mktemp("evil") / "k"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", k], check=True)
    sign(lab, k, rel, "file" if attack == "wrong_namespace" else L.NAMESPACE)
    if attack == "edited_after_signing":
        edit(lab, rel, scope="anything")
    with pytest.raises(L.LabError, match="signature does not verify"):
        go(lab)


def test_swapped_trust_root_is_caught_by_pin(lab, key, monkeypatch):
    sign(lab, key, at_question(lab, key))
    monkeypatch.setenv("RESEARCH_PI_KEY_FINGERPRINT", "SHA256:someone-else")
    with pytest.raises(L.LabError, match="does not match the pinned"):
        go(lab)


def test_gpu_and_paid_work_need_sufficient_approval(lab, key):
    advance_to(lab, "experimental-design", key)
    artifacts(lab)
    put(lab, f"experiments/{P}/pilot-resources.json",
        resources("pilot", estimated_gpu_hours=8, paid_api=True, estimated_paid=20))
    audit(lab)
    audit(lab, "statistics")
    with pytest.raises(L.LabError, match="GPU_EXPERIMENT is missing"):
        go(lab)
    for t in ("GPU_EXPERIMENT", "PAID_API"):
        sign(lab, key, lab.request_approval(P, t, "too small", 5, 5, "GBP"))
    with pytest.raises(L.LabError) as e:
        go(lab)
    assert "declared GPU hours exceed" in str(e.value) and "declared cost exceeds" in str(e.value)
    with pytest.raises(L.LabError, match="PUBLISH_RESEARCH is not authorized"):
        lab.authorize(P, "PUBLISH_RESEARCH")
    for t in ("GPU_EXPERIMENT", "PAID_API"):
        sign(lab, key, lab.request_approval(P, t, "enough", 20, 8, "GBP"))
    go(lab)
    assert "AUTHORIZED" in lab.authorize(P, "GPU_EXPERIMENT")


def test_unexecuted_run_cannot_pass(lab, key):
    advance_to(lab, "pilot-experiment", key)
    artifacts(lab)
    edit(lab, f"results/{P}/pilot/run-manifest.json", status="not_executed")
    assert any("only completed runs" in e for e in lab.gate(P)["errors"])


# ---------- file safety ----------
@pytest.mark.parametrize("bad", ["../outside", "/etc/passwd"])
def test_paths_cannot_escape(lab, bad):
    with pytest.raises(L.LabError, match="inside the repository"):
        lab.sha(bad)


def test_symlinked_artifact_is_rejected(lab):
    artifacts(lab)
    f = lab.root / f"literature/{P}/search-log.md"
    f.unlink()
    f.symlink_to(lab.root / f"literature/{P}/literature-matrix.md")
    with pytest.raises(L.LabError, match="symlinks"):
        lab.gate(P)


def test_append_only_check(lab):
    git = lambda *a: subprocess.run(["git", "-C", str(lab.root), "-c", "user.name=t", "-c", "user.email=t@example.org",
                                     "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
    git("init")
    artifacts(lab)
    rel = audit(lab, verdict="FAIL")
    card = put(lab, "knowledge/cards/demo.json", {})
    git("add", ".")
    git("commit", "-m", "base")
    assert lab.append_only_errors("HEAD") == []
    (lab.root / rel).unlink()
    edit(lab, f"evidence/{P}/claims/CL-0001.json", text="stronger claim")
    put(lab, card, {"changed": True})
    errs = lab.append_only_errors("HEAD")
    assert any(card in e for e in errs)
    assert any("deleted" in e for e in errs) and any("modified" in e for e in errs)


def test_gitignored_artifact_blocks_gate(lab, key):
    advance_to(lab, "pilot-experiment", key)
    artifacts(lab)
    subprocess.run(["git", "init", "-q", str(lab.root)], check=True)
    put(lab, ".gitignore", "*.npz\n")
    put(lab, f"results/{P}/pilot/activations.npz", "big")
    assert any("ignored by Git" in e for e in lab.gate(P)["errors"])
