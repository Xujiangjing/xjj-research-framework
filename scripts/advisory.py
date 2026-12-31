"""Check a self-contained advisory packet offline. Never reads or changes lab state."""
import argparse
import hashlib
import json
from pathlib import Path

ROLES = {
    "advocate": {"research-advocate"},
    "critic": {"adversarial-reviewer"},
    "technical": {"theory-researcher", "experimental-designer"},
    "chair": {"area-chair"},
}
ADVICE = {"PRIORITIZE", "REVISE", "NEEDS_EVIDENCE", "PARK", "COVERED"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strings(obj, *keys):
    for key in keys:
        require(isinstance(obj.get(key), str) and obj[key].strip(), f"missing text in {key}")


def unique(pairs):
    require(len(dict(pairs)) == len(pairs), "duplicate JSON field")
    return dict(pairs)


def fingerprint(brief):
    strings(brief, "project", "candidate", "revision", "question", "scope", "materials")
    core = brief["contributions"]
    require(isinstance(core, dict) and core, "list each indispensable contribution")
    for key in core:
        require(key.strip(), "missing contribution ID")
        strings(core, key)
    data = json.dumps(brief, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def check_panel(panel, expected, director, designers):
    require(set(panel) == ROLES.keys(), "need advocate, critic, technical reviewer and chair")
    authors, runs = {director}, set()
    for slot, roles in ROLES.items():
        member = panel[slot]
        strings(member, "author", "run", "memo", "role")
        require(member["role"] in roles, f"wrong role for {slot}")
        require(member["brief_sha256"] == expected, f"different input for {slot}")
        require(member["conflict"] is False, f"reassign conflicted {slot}")
        if slot != "chair":
            require(member["saw_peer_draft"] is False, f"exposed opening by {slot}")
        author, run = member["author"].strip(), member["run"].strip()
        require(author not in authors and run not in runs, "overlapping author or session")
        if slot == "chair":
            require(author not in designers, "chair participated in the design")
        authors.add(author)
        runs.add(run)
    return authors


def check_findings(findings, core, authors, chair):
    require(isinstance(findings, list), "findings must be a list")
    covered, distinct = set(), set()
    for row in findings:
        strings(row, "contribution", "source", "location", "author", "recorder", "reason")
        key = row["contribution"]
        require(key in core, f"unknown contribution {key}")
        require(row["relation"] in {"direct", "partial", "distinguishes"}, "invalid relation")
        require(row["access"] in {"metadata", "abstract", "review", "sections", "full_text"}, "invalid access")
        require(row["outcome"] in {"supports", "partially_supports", "does_not_support", "pending"},
                "invalid evidence status")
        producers = {row["author"].strip(), row["recorder"].strip()}
        require(chair not in producers, "chair helped produce a finding")
        if row["outcome"] != "pending":
            strings(row, "verifier", "verifier_role")
            require(row["verifier_role"] in {"citation-tracer", "literature-reviewer"},
                    "ineligible advisory verifier")
            excluded = authors | producers
            require(row["verifier"].strip() not in excluded, "verification conflict")
        if row["outcome"] != "supports" or row["access"] not in {"sections", "full_text"}:
            continue
        if row["current"] is not True:
            continue
        if row["relation"] == "direct":
            strings(row, "assumption_mapping")
            if row["entails"] is True:
                covered.add(key)
        elif row["relation"] == "distinguishes":
            strings(row, "test", "falsifier")
            distinct.add(key)
    return covered, distinct


def check(packet):
    require(set(packet) == {"brief", "director", "designers", "panel", "exchange", "findings", "advice", "gaps",
                            "dissent", "next_step", "stop", "reopen"}, "unexpected or missing packet fields")
    strings(packet, "director", "exchange", "dissent", "next_step", "stop", "reopen")
    brief = packet["brief"]
    designers = packet["designers"]
    require(isinstance(designers, list) and all(isinstance(d, str) and d.strip() for d in designers),
            "list prior design participants")
    authors = check_panel(packet["panel"], fingerprint(brief), packet["director"].strip(),
                          {d.strip() for d in designers})
    core = set(brief["contributions"])
    chair = packet["panel"]["chair"]["author"].strip()
    covered, distinct = check_findings(packet["findings"], core, authors, chair)
    advice, gaps = packet["advice"], packet["gaps"]
    require(advice in ADVICE, "unknown advice or formal action")
    require(isinstance(gaps, list) and all(isinstance(g, str) and g.strip() for g in gaps),
            "gaps must list missing decisive evidence")
    require(bool(gaps) == (advice == "NEEDS_EVIDENCE"), "name decisive gaps and use NEEDS_EVIDENCE")
    if covered & distinct:
        require(gaps, "flag contradictory findings as a decisive gap")
    if advice == "COVERED":
        require(covered == core, "missing independently supported coverage for every contribution")
    if advice == "PRIORITIZE":
        require(distinct, "missing independently supported distinguishing evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("fingerprint", "check"))
    parser.add_argument("packet", type=Path)
    args = parser.parse_args()
    try:
        packet = json.loads(args.packet.read_text(encoding="utf-8"), object_pairs_hook=unique)
        if args.command == "fingerprint":
            print(fingerprint(packet["brief"]))
        else:
            check(packet)
            print("Advisory structure OK. No approval or transition.")
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
