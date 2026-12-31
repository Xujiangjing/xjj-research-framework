"""Offline checks using a fictional candidate. No real research records."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import advisory


@pytest.fixture
def packet():
    return json.loads((ROOT / "docs/advisory-example.json").read_text())


def direct(packet):
    packet["advice"] = "COVERED"
    row = packet["findings"][0]
    row.update(relation="direct", assumption_mapping="same hypotheses and conclusion", entails=True)
    return row


def distinction(packet):
    packet["advice"] = "PRIORITIZE"
    row = packet["findings"][0]
    row.update(relation="distinguishes", test="vary mass at fixed mean", falsifier="a uniform bound")
    return row


@pytest.mark.parametrize("action", ["GO", "NO-GO", "PIVOT", "BLOCK", "HOLD", "STOP"])
def test_no_formal_action(packet, action):
    packet["advice"] = action
    with pytest.raises(ValueError, match="formal action"):
        advisory.check(packet)


def test_require_all_openings(packet):
    del packet["panel"]["critic"]
    with pytest.raises(ValueError, match="need advocate"):
        advisory.check(packet)


@pytest.mark.parametrize("slot,field,value", [
    ("technical", "role", "research-integrity-auditor"),
    ("advocate", "saw_peer_draft", True),
    ("critic", "saw_peer_draft", True),
    ("technical", "conflict", True),
    ("chair", "author", "fixture-designer"),
    ("chair", "author", "fixture-director"),
    ("chair", "author", "fixture-critic "),
    ("chair", "author", "fixture-librarian"),
    ("chair", "run", "session-advocate"),
    ("chair", "brief_sha256", "outdated"),
])
def test_panel_conflicts_and_mismatch(packet, slot, field, value):
    packet["panel"][slot][field] = value
    with pytest.raises(ValueError):
        advisory.check(packet)


def test_changed_materials_require_fresh_acknowledgements(packet):
    packet["brief"]["materials"] += " Added supplement."
    with pytest.raises(ValueError, match="different input"):
        advisory.check(packet)


@pytest.mark.parametrize("who", ["critic", "chair", "director", "librarian", "advocate"])
def test_verifier_conflict(packet, who):
    direct(packet)["verifier"] = "fixture-" + who
    with pytest.raises(ValueError, match="verification conflict"):
        advisory.check(packet)


def test_new_profiles_cannot_verify(packet):
    direct(packet)["verifier_role"] = "theory-researcher"
    with pytest.raises(ValueError, match="ineligible"):
        advisory.check(packet)


@pytest.mark.parametrize("field,value", [
    ("access", "abstract"), ("access", "review"), ("access", "metadata"),
    ("entails", False), ("assumption_mapping", " "), ("current", False),
    ("relation", "partial"), ("outcome", "partially_supports"), ("outcome", "pending"),
])
def test_coverage_requires_current_passage_level_entailment(packet, field, value):
    direct(packet)[field] = value
    with pytest.raises(ValueError):
        advisory.check(packet)


def test_verified_mapping_must_cover_each_contribution(packet):
    direct(packet)
    advisory.check(packet)
    packet["brief"]["contributions"]["K2"] = "A second necessary conclusion."
    for member in packet["panel"].values():
        member["brief_sha256"] = advisory.fingerprint(packet["brief"])
    with pytest.raises(ValueError, match="every contribution"):
        advisory.check(packet)


def test_no_hits_or_analogy_do_not_justify_priority(packet):
    packet["advice"] = "PRIORITIZE"
    for findings in [packet["findings"], []]:
        packet["findings"] = findings
        with pytest.raises(ValueError, match="distinguishing"):
            advisory.check(packet)


@pytest.mark.parametrize("field,value", [
    ("falsifier", ""), ("test", " "), ("current", False), ("access", "abstract"),
    ("outcome", "does_not_support"),
])
def test_priority_requires_positive_testable_evidence(packet, field, value):
    row = distinction(packet)
    packet["panel"]["technical"]["role"] = "experimental-designer"
    advisory.check(packet)
    row[field] = value
    with pytest.raises(ValueError):
        advisory.check(packet)


def test_missing_evidence_and_conflicting_findings(packet):
    covered = direct(packet).copy()
    distinction(packet)
    packet["findings"].append(covered)
    with pytest.raises(ValueError, match="contradictory"):
        advisory.check(packet)
    packet["gaps"] = ["Resolve disagreement over the theorem assumptions."]
    with pytest.raises(ValueError, match="NEEDS_EVIDENCE"):
        advisory.check(packet)
    packet["advice"] = "NEEDS_EVIDENCE"
    advisory.check(packet)
    packet["gaps"] = []
    with pytest.raises(ValueError):
        advisory.check(packet)


def test_cli_reads_only_supplied_packet(tmp_path, packet):
    script = ROOT / "scripts/advisory.py"
    path = tmp_path / "case.json"
    original = json.dumps(packet)
    path.write_text(original)
    for action, expected in [("fingerprint", packet["panel"]["critic"]["brief_sha256"]),
                             ("check", "No approval or transition")]:
        run = subprocess.run([sys.executable, script, action, path], cwd=tmp_path,
                             capture_output=True, text=True, check=True)
        assert expected in run.stdout
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_text() == original
    path.write_text('{"advice":"GO","advice":"PARK"}')
    run = subprocess.run([sys.executable, script, "check", path], capture_output=True, text=True)
    assert run.returncode == 2 and "duplicate JSON field" in run.stderr
