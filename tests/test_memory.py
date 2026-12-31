"""Read-only repository smoke test and fictional examples of versioned notes."""
import json
import pytest
from test_lab import P, REPO, T, claim, edit, lab, put, verify  # noqa: F401
import memory as M
from lab import Lab, LabError


def test_repository_cards():
    memory = M.Memory(Lab(REPO))
    memory.read_cards()
    # Exercise the real checkout in CI without printing evidence or relying on a fixed claim count.
    for row in memory.search("", include_history=True):
        if row["type"] == "CLAIM":
            assert row["state"] in {"SUPPORTED", "RECHECK", "SUPERSEDED"}
            assert memory.lab.sha(row["path"]) == row["sha256"]


@pytest.fixture
def cards():
    return json.loads((REPO / "docs/memory-example.json").read_text())


def install(lab, cards):
    for c in cards:
        put(lab, f"knowledge/cards/{c['id']}.json", c)
    memory = M.Memory(lab)
    memory.read_cards()
    return memory


def test_example_no_gate_or_record_effect(lab, cards, monkeypatch, capsys):
    before = lab.gate(P)
    m = install(lab, cards)
    assert before == lab.gate(P)
    assert [r["card"] for r in m.history("group-check")] == cards
    assert len(list(m.search("rare-groups"))) == 1
    assert len(list(m.search("rare-groups", include_history=True))) == 4
    files = lab.files("**/*")
    monkeypatch.setattr(M, "ROOT", lab.root)
    M.main(["check"])
    M.main(["history", "group-check"])
    M.main(["search", "rare-groups", "--all-versions", "--limit", "1"])
    captured = capsys.readouterr()
    assert "ADVISORY_ONLY" in captured.out and "Truncated" in captured.err
    assert lab.files("**/*") == files and before == lab.gate(P)


@pytest.mark.parametrize("i,patch", [
    (0, {"falsifier": " "}), (0, {"refs": ["CL-0001"]}), (0, {"project": "absent"}),
    (0, {"id": "../demo"}), (0, {"previous": "group-v2"}), (0, {"created_at": "2026-02-30T00:00:00Z"}),
    (0, {"refs": ["demo:CL-0099"]}), (1, {"status": "NO-GO"}), (1, {"reopen": ""}),
    (1, {"status": "REFUTED"}), (1, {"previous": None}), (2, {"previous": "absent"}),
    (3, {"minutes": 0}), (3, {"minutes": True}), (3, {"command": "run"}), (3, {"previous": "group-review"}),
    (3, {"reserved_split": " Fictional-Count-Tables-A "}), (3, {"next_if_null": ""}),
])
def test_invalid_cards(lab, cards, i, patch):
    cards[i].update(patch)
    with pytest.raises((LabError, ValueError)):
        install(lab, cards)


def test_cross_project_lookup_preserves_original_label(lab, cards):
    put(lab, "research/other/project.json", dict(id="other", title="Other", created_at=T, legacy_records=[]))
    card = cards[0] | dict(project="other", refs=["demo:CL-0001"])
    m = install(lab, [card])
    assert list(m.search("synthetic"))[0]["label"] == "AUTHOR_REPORTED"
    result, = m.search("group-v1", project="other")
    assert result["source_labels"] == {"demo:CL-0001": ["AUTHOR_REPORTED", "SUPPORTED"]}
    assert result["type"] == "ADVISORY_ONLY"
    assert not list(m.search("group-v1", project="demo"))
    with pytest.raises(LabError):
        list(m.search("x", project="unknown"))


def test_stale_dependency_propagates_to_insight(lab):
    for n in (2, 3):
        cid = f"CL-000{n}"
        claim(lab, cid, label="INFERENCE", ev=(), based_on=[f"CL-000{n-1}"])
        verify(lab, cid)
    card = dict(id="note", project=P, author="fixture", created_at=T, previous=None, tags=["transfer"],
                refs=["demo:CL-0003"], text="Synthetic deduction", scope="Two groups", kind="insight",
                boundary="Condition A", open_question="What if A fails?", change="First observation")
    m = install(lab, [card])
    assert m.card_state(card) == "SOURCES_SUPPORTED"
    claim(lab, "CL-0004", supersedes="CL-0001")
    m = M.Memory(lab)
    m.read_cards()
    assert m.card_state(card) == "RECHECK"
    assert not list(m.search("demo:CL-0001"))
    assert list(m.search("demo:CL-0001", include_history=True))[0]["state"] == "SUPERSEDED"


def test_mismatched_hash_and_contradictory_checks(lab):
    assert M.Memory(lab).state("demo:CL-0001") == "SUPPORTED"
    edit(lab, "evidence/demo/claims/CL-0001.json", text="Different")
    assert M.Memory(lab).state("demo:CL-0001") == "RECHECK"
    verify(lab)
    verify(lab, by="adversarial-reviewer", outcome="partially_supports")
    assert M.Memory(lab).state("demo:CL-0001") == "RECHECK"


def test_duplication_requires_primary_passage_and_current_support(lab, cards):
    install(lab, cards[:1])
    outcome = cards[1] | dict(status="DUPLICATED", refs=["demo:CL-0001"])
    path = put(lab, "exploration/check.json", outcome)
    with pytest.raises(LabError, match="verified section"):
        M.Memory(lab).read_cards(path)
    claim(lab, label="VERIFIED_FACT")
    verify(lab)
    M.Memory(lab).read_cards(path)
    claim(lab, "CL-0002", supersedes="CL-0001")
    with pytest.raises(LabError, match="recheck"):
        M.Memory(lab).read_cards(path)
    m = install(lab, [outcome])
    assert m.card_state(outcome) == "RECHECK"


def test_plan_carries_parent_sources(lab, cards):
    cards[2]["refs"] = ["demo:CL-0001"]
    with pytest.raises(LabError, match="hypothesis sources"):
        install(lab, cards)


def test_draft_rejects_bad_paths_duplicate_ids_and_keys(lab, cards):
    install(lab, cards[:1])
    for path in ["../other.json", "research/demo/project.json", "/tmp/file.json",
                 put(lab, "exploration/a.json", cards[0]),
                 put(lab, "exploration/b.json", '{"id":"a","id":"b"}')]:
        with pytest.raises(LabError):
            M.Memory(lab).read_cards(path)
