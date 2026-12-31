"""Read-only search across lab claims and optional research notes. Never runs an experiment."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

from lab import Lab, LabError

ROOT = Path(__file__).resolve().parents[1]
KINDS = {
    "insight": {"boundary", "open_question"},
    "hypothesis": {"alternative", "prediction", "falsifier"},
    "outcome": {"reason", "survives", "reopen"},
    "plan": {"baseline", "contrast", "measure", "falsifier", "exploration_split",
             "reserved_split", "stop", "next_if_null"},
}
OUTCOMES = {"DUPLICATED", "REFUTED", "INCONCLUSIVE", "LOW_IMPACT", "INFEASIBLE", "PARKED", "SUPERSEDED"}
COMMON = {"id", "kind", "project", "author", "created_at", "text", "scope", "tags",
          "refs", "previous", "change"}
ID = re.compile(r"[a-z0-9][a-z0-9-]{1,79}")


def require(condition, message):
    if not condition:
        raise LabError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def validate_card(card):
    require(isinstance(card, dict), "expected a JSON object")
    kind = card.get("kind")
    require(nonempty(kind) and kind in KINDS, "unknown card kind")
    extra = {"status"} if kind == "outcome" else {"minutes"} if kind == "plan" else set()
    fields = COMMON | KINDS[kind] | extra
    require(set(card) == fields, f"missing or unexpected fields {sorted(set(card) ^ fields)}")
    for key in fields - {"tags", "refs", "previous", "minutes"}:
        require(nonempty(card[key]), f"missing text in {key}")
    require(ID.fullmatch(card["id"]), "invalid card id")
    parent = card["previous"]
    require(parent is None or (nonempty(parent) and ID.fullmatch(parent)), "invalid previous id")
    stamp = card["created_at"]
    require(dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%dT%H:%M:%SZ") == stamp,
            "expected UTC timestamp")
    for key in ("tags", "refs"):
        items = card[key]
        require(isinstance(items, list) and all(nonempty(x) for x in items)
                and len(set(items)) == len(items), f"invalid or repeated {key}")
    require(card["tags"], "provide a search tag")
    for ref in card["refs"]:
        require(re.fullmatch(r"[a-z0-9][a-z0-9-]{1,63}:CL-[0-9]{4}", ref), f"bad reference {ref}")
    if kind == "insight":
        require(card["refs"], "an insight needs a source claim")
    if kind == "outcome":
        require(card["status"] in OUTCOMES, "unknown outcome")
        require(parent, "an outcome must identify its earlier version")
        if card["status"] in {"DUPLICATED", "REFUTED"}:
            require(card["refs"], "a decisive outcome needs sources")
    if kind == "plan":
        require(parent, "a plan needs a hypothesis")
        require(type(card["minutes"]) is int and card["minutes"] > 0, "positive time ceiling required")
        require(card["exploration_split"].strip().casefold() != card["reserved_split"].strip().casefold(),
                "reserve separate data for confirmation")


class Memory:
    def __init__(self, lab):
        self.lab = lab
        self.projects = set(lab.projects())
        self.cards = {}
        self.sources = {}
        self.states = {}
        self.retired = set()
        self.revised = set()

    def load_project(self, project):
        require(project in self.projects, f"unknown project {project}")
        if project not in self.sources:
            claims, evidence, checks, errors = self.lab.knowledge(project)
            require(not errors, f"{project}: {errors[:3]}")
            self.sources[project] = claims, evidence, checks
            self.retired.update((project, c["supersedes"]) for c in claims.values() if c.get("supersedes"))
        return self.sources[project]

    def claim(self, ref):
        project, cid = ref.split(":")
        claims, _, _ = self.load_project(project)
        require(cid in claims, f"unknown source {ref}")
        return claims[cid]

    def state(self, ref):
        if ref not in self.states:
            self.states[ref] = self._support(ref)
        return self.states[ref]

    def _support(self, ref):
        """Independent support applies to the labelled statement, including all its premises."""
        project, cid = ref.split(":")
        claim = self.claim(ref)
        _, evidence, checks = self.sources[project]
        if (project, cid) in self.retired:
            return "SUPERSEDED"
        if claim["label"] in {"UNVERIFIED", "HYPOTHESIS"}:
            return "RECHECK"
        if not self.lab.is_verified(claim, evidence, checks):
            return "RECHECK"
        if any(self.state(f"{project}:{dep}") != "SUPPORTED" for dep in claim["based_on"]):
            return "RECHECK"
        return "SUPPORTED"

    def card_state(self, card):
        refs = card["refs"]
        if not refs:
            return "NO_SOURCES"
        if any(self.state(ref) != "SUPPORTED" for ref in refs):
            return "RECHECK"
        return "SOURCES_SUPPORTED"

    def primary_fact(self, ref):
        claim = self.claim(ref)
        evidence = self.sources[claim["project"]][1]
        return claim["label"] == "VERIFIED_FACT" and any(
            evidence[e]["kind"] == "primary_source"
            and evidence[e]["source"]["access_level"] in {"sections", "full_text"}
            for e in claim["evidence_ids"])

    def read_cards(self, draft=None):
        paths = self.lab.files("knowledge/cards/**/*")
        if draft is not None:
            require(re.fullmatch(r"exploration/[a-zA-Z0-9_/-]+\.json", draft), "use a draft in exploration/")
            paths.append(draft)
        for path in paths:
            card = self.lab.read_json(path)
            try:
                validate_card(card)
                key = card["id"]
                require(path == draft or path == f"knowledge/cards/{key}.json", "wrong filename")
                require(key not in self.cards, "duplicate card id")
                require(card["project"] in self.projects, "unregistered project")
                for ref in card["refs"]:
                    self.claim(ref)
                if card.get("status") in {"REFUTED", "DUPLICATED"}:
                    if card["status"] == "DUPLICATED":
                        require(any(self.primary_fact(r) for r in card["refs"]),
                                "duplication needs a verified section or full text")
                    else:
                        require(any(self.claim(r)["label"] in {"VERIFIED_FACT", "EXPERIMENTAL_OBSERVATION"}
                                    for r in card["refs"]), "refutation needs a fact or observation")
                    if path == draft:
                        require(self.card_state(card) == "SOURCES_SUPPORTED", "recheck decisive sources")
                self.cards[key] = card
            except (LabError, ValueError) as exc:
                raise LabError(f"{path}: {exc}") from exc
        for key, card in self.cards.items():
            previous = card["previous"]
            if previous is None:
                continue
            parent = self.cards.get(previous)
            require(parent and parent["project"] == card["project"], f"{key}: missing or foreign previous card")
            require(parent["created_at"] < card["created_at"], f"{key}: previous card must be older")
            if card["kind"] == "plan":
                require(parent["kind"] == "hypothesis", f"{key}: plan must follow a hypothesis")
                require(set(parent["refs"]) <= set(card["refs"]), f"{key}: include the hypothesis sources")
            self.revised.add(previous)

    def note(self, card):
        return {"type": "ADVISORY_ONLY", "card": card, "source_state": self.card_state(card),
                "source_labels": {r: [self.claim(r)["label"], self.state(r)] for r in card["refs"]},
                "has_successor": card["id"] in self.revised}

    def history(self, key):
        require(key in self.cards, f"unknown card {key}")
        chain = []
        while key:
            card = self.cards[key]
            chain.append(self.note(card))
            key = card["previous"]
        return reversed(chain)

    def search(self, query, project=None, include_history=False):
        projects = sorted(self.projects) if not project else [project]
        for p in projects:
            self.load_project(p)
        for card in sorted(self.cards.values(), key=lambda c: c["created_at"], reverse=True):
            key = card["id"]
            if card["project"] not in projects or (key in self.revised and not include_history):
                continue
            if any(query.casefold() in str(value).casefold() for value in card.values() if value is not None):
                yield self.note(card)
        for p in projects:
            claims, _, _ = self.sources[p]
            for cid, c in sorted(claims.items(), reverse=True):
                if (p, cid) in self.retired and not include_history:
                    continue
                ref = f"{p}:{cid}"
                if query.casefold() not in f"{ref} {c['label']} {c['text']}".casefold():
                    continue
                yield {"type": "CLAIM", "ref": ref, "label": c["label"], "state": self.state(ref),
                       "created_at": c["created_at"], "author_role": c["author_role"],
                       "text": c["text"], "sha256": c["_sha"], "evidence_ids": c["evidence_ids"],
                       "based_on": c["based_on"], "path": f"evidence/{p}/claims/{cid}.json"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    cmd.add_parser("check").add_argument("--draft")
    cmd.add_parser("history").add_argument("id")
    search = cmd.add_parser("search")
    search.add_argument("query")
    search.add_argument("--project")
    search.add_argument("--all-versions", action="store_true")
    search.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        memory = Memory(Lab(ROOT))
        memory.read_cards(getattr(args, "draft", None))
        if args.action == "check":
            for key, card in memory.cards.items():
                if memory.card_state(card) == "RECHECK":
                    print(f"RECHECK {key}: review changed or unsupported premises", file=sys.stderr)
            print(f"{len(memory.cards)} structurally valid cards. No scientific or execution approval.")
            return
        if args.action == "history":
            rows = memory.history(args.id)
        else:
            require(args.limit > 0, "limit must be positive")
            rows = memory.search(args.query, args.project, args.all_versions)
        for index, row in enumerate(rows):
            if args.action == "search" and index >= args.limit:
                print("Truncated. Raise --limit or narrow the search.", file=sys.stderr)
                break
            print(json.dumps(row, ensure_ascii=False, sort_keys=True))
    except (LabError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
