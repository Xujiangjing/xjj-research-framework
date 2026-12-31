#!/usr/bin/env python3
"""Research workflow validator and gatekeeper.

Phase is never stored: it is derived by replaying the hash-chained transition
records in decisions/<project>/. This tool checks structure, hashes, declared
roles and signatures. It cannot judge whether the science is right.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import jsonschema

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_decision  # noqa: E402  (reused legacy validator)

NAMESPACE = "xjj-research-approval"
PRINCIPAL = "principal-investigator"
GENESIS = "genesis"
TERMINAL = ("completed", "closed")
APPEND_ONLY = ("knowledge/cards/", "audits/", "decisions/", "evidence/", ":(glob)literature/*/gateway/**", ":(glob)literature/*/documents/**")
PLACEHOLDER = "TEMPLATE_PLACEHOLDER"


class LabError(Exception):
    pass


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k!r}")
        out[k] = v
    return out


class Lab:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.cfg = self.read_json("workflows/lifecycle.json")
        self.phases = {p["id"]: p for p in self.cfg["phases"]}
        self.order = [p["id"] for p in self.cfg["phases"]]
        self.schemas = {
            f.name.removesuffix(".schema.json"): json.loads(f.read_text(encoding="utf-8"))
            for f in (self.root / "workflows/schemas").glob("*.schema.json")
        }

    # ---------- files ----------
    def path(self, rel: str) -> Path:
        p = self.root / rel
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise LabError(f"{rel}: path must stay inside the repository")
        cur = p
        while cur != self.root:
            if cur.is_symlink():
                raise LabError(f"{rel}: symlinks are not allowed")
            cur = cur.parent
        return p

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def sha(self, rel: str) -> str:
        p = self.path(rel)
        if not p.is_file():
            raise LabError(f"{rel}: file is missing")
        return sha_bytes(p.read_bytes())

    def read_json(self, rel: str):
        try:
            return json.loads(self.path(rel).read_text(encoding="utf-8"), object_pairs_hook=no_duplicates)
        except (OSError, ValueError) as e:
            raise LabError(f"{rel}: unreadable JSON ({e})") from e

    def load(self, rel: str, schema: str, project: str | None = None):
        rec = self.read_json(rel)
        errs = sorted(jsonschema.Draft202012Validator(self.schemas[schema]).iter_errors(rec), key=str)
        if errs:
            raise LabError(f"{rel}: schema {schema}: " + "; ".join(
                f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in errs[:5]))
        if project and rec.get("project") != project:
            raise LabError(f"{rel}: belongs to project {rec.get('project')!r}, expected {project!r}")
        return rec

    def write_new(self, rel: str, record: dict):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("x", encoding="utf-8") as f:  # never overwrite a record
            json.dump(record, f, indent=2, ensure_ascii=False)
            f.write("\n")

    def files(self, pattern: str) -> list[str]:
        return sorted(self.rel(f) for f in self.root.glob(pattern)
                      if (f.is_file() or f.is_symlink()) and f.name not in (".gitkeep", ".DS_Store"))

    def projects(self) -> list[str]:
        return [Path(f).parent.name for f in self.files("research/*/project.json")]

    def require_project(self, project: str):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,63}", project) or project not in self.projects():
            raise LabError(f"unknown project {project!r}")

    # ---------- claims and evidence ----------
    def knowledge(self, project: str):
        """Return (claims, evidence, verifications, errors)."""
        errors, claims, evidence, checks = [], {}, {}, []
        for folder, schema, store in (("claims", "claim", claims), ("sources", "evidence", evidence)):
            for f in self.files(f"evidence/{project}/{folder}/*.json"):
                try:
                    r = self.load(f, schema, project)
                    if Path(f).stem != r["id"]:
                        raise LabError(f"{f}: file name must equal id {r['id']}")
                    store[r["id"]] = {**r, "_sha": self.sha(f)}
                except LabError as e:
                    errors.append(str(e))
        for f in self.files(f"evidence/{project}/verifications/*.json"):
            try:
                checks.append(self.load(f, "verification", project))
            except LabError as e:
                errors.append(str(e))
        for ev in evidence.values():
            if ev["kind"] == "experiment_artifact":
                try:
                    if self.sha(ev["artifact"]["path"]) != ev["artifact"]["sha256"]:
                        errors.append(f"{ev['id']}: artifact changed since it was recorded")
                except LabError as e:
                    errors.append(f"{ev['id']}: {e}")
            elif ev["source"].get("gateway_log"):
                errors += self.gateway_evidence_errors(ev)
        for c in claims.values():
            errors += self.claim_errors(c, claims, evidence, checks)
        return claims, evidence, checks, errors

    def gateway_evidence_errors(self, ev) -> list[str]:
        """Evidence taken from the search gateway may not claim more than the gateway returned."""
        src, ref = ev["source"], ev["source"]["gateway_log"]
        try:
            if not ref["path"].startswith(f"literature/{ev['project']}/gateway/"):
                raise LabError("cited gateway log is outside this project's gateway folder")
            if self.sha(ref["path"]) != ref["sha256"]:
                raise LabError("gateway log changed since it was recorded")
            log = self.load(ref["path"], "search-log", ev["project"])
            papers = log["papers"]
        except LabError as e:
            return [f"{ev['id']}: {e}"]
        want = re.sub(r"^(arxiv|doi|s2|openalex|openreview):", "", src["identifier"].lower())
        if re.fullmatch(r"(\d{4}\.\d{4,5}|[a-z.-]+/\d{7})v\d+", want):  # logs store arXiv ids without a version
            want = want.rpartition("v")[0]
        levels = {p["evidence_level"] for p in papers if want in {v.lower() for v in p["ids"].values()}}
        if not levels:
            return [f"{ev['id']}: {src['identifier']} is not in the cited gateway log"]
        if src["access_level"] == "review":
            return self.review_quote_errors(ev, log)
        if src["access_level"] != "metadata" and not (src["access_level"] == "abstract" and "abstract" in levels):
            return [f"{ev['id']}: access level {src['access_level']} exceeds what the gateway returned "
                    f"({', '.join(sorted(levels))}); the gateway never provides full text"]
        return []

    @staticmethod
    def review_quote_errors(ev, log) -> list[str]:
        """A quoted review must be in the log, word for word, in the named field of the named note."""
        ref, squash = ev["source"]["review_note"], lambda v: " ".join(str(v).split())
        note = next((n for n in log.get("review_notes", []) if n["id"] == ref["id"]), None)
        if note is None:
            return [f"{ev['id']}: review note {ref['id']} is not in the cited gateway log"]
        if note["forum"] not in ev["source"]["identifier"]:
            return [f"{ev['id']}: review note {ref['id']} belongs to another paper ({note['forum']})"]
        if ev["source"]["url"] != note["url"]:
            return [f"{ev['id']}: url must be the note's own link, {note['url']}"]
        text, quote = squash(note["fields"].get(ref["field"], "")), squash(ref["quote"])
        if quote != text and (len(quote) < 15 or quote not in text):
            return [f"{ev['id']}: the quote is not in field {ref['field']!r} of review note {ref['id']} "
                    "(quote at least 15 characters, or the whole field)"]
        return []

    def is_verified(self, claim, evidence, checks) -> bool:
        """An independent, current, supporting verification exists and none contradicts it."""
        ok = False
        for v in checks:
            if v["claim_id"] != claim["id"] or v["claim_sha256"] != claim["_sha"]:
                continue
            if any(e["id"] not in evidence or evidence[e["id"]]["_sha"] != e["sha256"] for e in v["evidence"]):
                continue
            if {e["id"] for e in v["evidence"]} != set(claim["evidence_ids"]):
                continue
            authors = {claim["author_role"]} | {evidence[i]["recorded_by"] for i in claim["evidence_ids"]}
            if v["verified_by"] in authors or v["verified_by"] not in self.cfg["claim_verifier_roles"]:
                continue
            if v["outcome"] != "supports":
                return False
            ok = True
        return ok

    def claim_errors(self, c, claims, evidence, checks) -> list[str]:
        cid, label, errs = c["id"], c["label"], []
        missing = [e for e in c["evidence_ids"] if e not in evidence]
        if missing:
            return [f"{cid}: evidence record does not exist: {', '.join(missing)}"]
        evs = [evidence[e] for e in c["evidence_ids"]]
        errs += [f"{cid}: based_on references unknown claim {b}" for b in c["based_on"] if b not in claims]
        if c.get("supersedes") and c["supersedes"] not in claims:
            errs.append(f"{cid}: supersedes unknown claim {c['supersedes']}")
        seen, stack = set(), list(c["based_on"])
        while stack:
            b = stack.pop()
            if b == cid:
                errs.append(f"{cid}: circular based_on chain")
                break
            if b not in seen and b in claims:
                seen.add(b)
                stack += claims[b]["based_on"]
        strong = [e for e in evs if e["kind"] == "experiment_artifact" or (
            e["kind"] == "primary_source" and e["source"]["access_level"] in ("full_text", "sections"))]
        if label == "VERIFIED_FACT":
            if not strong:
                errs.append(f"{cid}: VERIFIED_FACT needs primary full-text/section evidence or an experiment artifact")
            elif not self.is_verified(c, evidence, checks):
                errs.append(f"{cid}: VERIFIED_FACT has no current independent verification record")
        elif label == "AUTHOR_REPORTED" and not any(
                e["kind"] == "primary_source" and e["source"]["access_level"] != "metadata" for e in evs):
            errs.append(f"{cid}: AUTHOR_REPORTED needs a primary_source evidence record beyond bibliographic metadata")
        elif label == "EXPERIMENTAL_OBSERVATION" and not any(e["kind"] == "experiment_artifact" for e in evs):
            errs.append(f"{cid}: EXPERIMENTAL_OBSERVATION needs an experiment_artifact evidence record")
        elif label == "INFERENCE" and not c["based_on"]:
            errs.append(f"{cid}: INFERENCE must name the claims it is based_on")
        elif label == "HYPOTHESIS" and not c.get("falsifier", "").strip():
            errs.append(f"{cid}: HYPOTHESIS needs a falsifier")
        return errs

    def material_claim_errors(self, project) -> list[str]:
        claims, evidence, checks, errs = self.knowledge(project)
        dead = {c["supersedes"] for c in claims.values() if c.get("supersedes")}
        live = [c for c in claims.values() if c["material"] and c["id"] not in dead]
        if not live:
            errs.append("no material claim is recorded for this project")
        for c in live:
            if c["label"] == "UNVERIFIED":
                errs.append(f"{c['id']}: a material claim is still UNVERIFIED")
            elif c["label"] in ("AUTHOR_REPORTED", "EXPERIMENTAL_OBSERVATION", "INFERENCE") \
                    and not self.is_verified(c, evidence, checks):
                errs.append(f"{c['id']}: material claim lacks a current independent verification record")
            for b in c["based_on"]:
                if b in dead or claims.get(b, {}).get("label") == "UNVERIFIED":
                    errs.append(f"{c['id']}: based on superseded or UNVERIFIED claim {b}")
        return errs

    # ---------- gate ----------
    def subject(self, project: str, phase: str) -> list[dict]:
        found = set(self.files(f"evidence/{project}/**/*.json"))
        for g in self.phases[phase]["subject_globs"]:
            g = g.replace("{p}", project)
            found |= set(self.files(g + "/*" if g.endswith("**") else g))
        return [{"path": f, "sha256": self.sha(f)} for f in sorted(found)]

    @staticmethod
    def digest(project, phase, head, subject) -> str:
        body = {"project": project, "phase": phase, "chain_head": head, "subject": subject}
        return sha_bytes(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())

    def artifact_errors(self, project: str, phase: str) -> list[str]:
        spec, errs = self.phases[phase], []
        for a in spec["required_artifacts"]:
            a = a.replace("{p}", project)
            try:
                text = self.path(a).read_text(encoding="utf-8") if self.path(a).is_file() else None
            except (LabError, UnicodeDecodeError) as e:
                errs.append(f"{a}: {e}")
                continue
            if text is None:
                errs.append(f"{a}: required artifact is missing")
            elif not text.strip() or PLACEHOLDER in text:
                errs.append(f"{a}: required artifact is empty or still a template")
        try:
            if spec["resources_file"]:
                self.load(spec["resources_file"].replace("{p}", project), "resources", project)
            if spec["run_manifest"]:
                f = spec["run_manifest"].replace("{p}", project)
                m = self.load(f, "run-manifest", project)
                if m["status"] != "completed":
                    errs.append(f"{f}: run status is {m['status']}; only completed runs can pass")
                for o in m["outputs"]:
                    if self.sha(o["path"]) != o["sha256"]:
                        errs.append(f"{o['path']}: output hash differs from run manifest")
                stage = {"pilot-experiment": "pilot", "full-experiment": "full"}.get(phase)
                if stage:
                    r = self.load(f"experiments/{project}/{stage}-resources.json", "resources", project)
                    if m["actual_paid"] > r["estimated_paid"] or m["actual_gpu_hours"] > r["estimated_gpu_hours"]:
                        errs.append(f"{f}: actual resource use exceeds the declared amount")
        except LabError as e:
            errs.append(str(e))
        return errs

    def needed_approvals(self, project, phase):
        """Approval types needed to leave `phase`, plus the resource declaration if any."""
        spec, res = self.phases[phase], None
        need = list(spec["human_approvals"])
        if spec["resources_file"]:
            res = self.load(spec["resources_file"].replace("{p}", project), "resources", project)
            if res["gpu_intensive"] or res["estimated_gpu_hours"] > self.cfg["gpu_hours_without_approval"]:
                need.append("GPU_EXPERIMENT")
            if res["paid_api"] or res["estimated_paid"] > 0:
                need.append("PAID_API")
        return need, res

    def audits_for(self, project, phase, digest, subject):
        """Return (passing audit refs by type, errors) for one exact digest."""
        passing, errs, stale = {}, [], set()
        spec = self.phases[phase]
        for f in self.files(f"audits/{project}/*.json"):
            try:
                a = self.load(f, "audit", project)
            except LabError as e:
                errs.append(str(e))
                continue
            if a["phase"] != phase:
                continue
            if a["gate_digest"] != digest:
                stale.add(a["type"])
                continue
            role = self.cfg["audit_roles"][a["type"]]
            if a["auditor_role"] != role or role in spec["producer_roles"]:
                errs.append(f"{f}: {a['type']} audit must come from independent role {role}")
            elif a["subject"] != subject or self.digest(project, phase, a["chain_head"], a["subject"]) != digest:
                errs.append(f"{f}: audit subject does not match its digest")
            elif a["verdict"] == "FAIL":
                errs.append(f"{f}: {a['type']} audit verdict is FAIL for these exact artifacts")
            else:
                passing[a["type"]] = {"path": f, "sha256": self.sha(f)}
        for t in spec["required_audits"]:
            if t not in passing:
                errs.append(f"{t} audit is stale: artifacts or history changed after it" if t in stale
                            else f"{t} audit is missing")
        return passing, errs

    def signer_errors(self) -> list[str]:
        """Check the trust root, and the out-of-repository key pin when one is configured."""
        keys = [ln.split() for ln in self.path("workflows/allowed_signers").read_text().splitlines()
                if ln.strip() and not ln.lstrip().startswith("#")]
        pins, errs = os.environ.get("RESEARCH_PI_KEY_FINGERPRINT", "").replace(",", " ").split(), []
        for parts in keys:
            blob = next((parts[i + 1] for i, x in enumerate(parts[:-1])
                         if x.startswith(("ssh-", "ecdsa-", "sk-"))), None)
            if parts[0] != PRINCIPAL or blob is None:
                errs.append("workflows/allowed_signers: only principal-investigator keys are allowed")
                continue
            fp = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(blob)).digest()).decode().rstrip("=")
            if pins and fp not in pins:
                errs.append(f"workflows/allowed_signers: key {fp} does not match the pinned PI fingerprint")
        return errs

    def approval_valid(self, rel: str) -> str | None:
        """Return an error, or None when the PI signature is good."""
        sig = self.path(rel + ".sig")
        if not sig.is_file():
            return f"{rel}: not signed by the Principal Investigator"
        if self.signer_errors():
            return f"{rel}: PI trust root is invalid"
        r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(self.path("workflows/allowed_signers")),
                            "-I", PRINCIPAL, "-n", NAMESPACE, "-s", str(sig)],
                           input=self.path(rel).read_bytes(), capture_output=True)
        return None if r.returncode == 0 else f"{rel}: PI signature does not verify"

    def approvals_for(self, project, phase, digest, audits, need, res):
        good, errs = {}, []
        for f in self.files(f"decisions/{project}/approvals/*.json"):
            try:
                a = self.load(f, "approval", project)
            except LabError as e:
                errs.append(str(e))
                continue
            if a["phase"] != phase or a["gate_digest"] != digest or a["type"] not in need:
                continue
            problem = self.approval_valid(f)
            if not problem and any(x not in a["audits"] for x in audits.values()):
                problem = f"{f}: approval does not cover the current audit records"
            if not problem and res and a["type"] == "PAID_API" and (
                    res["estimated_paid"] > a["max_paid"] or res["currency"] != a["currency"]):
                problem = f"{f}: declared cost exceeds the approved amount or uses another currency"
            if not problem and res and a["type"] == "GPU_EXPERIMENT" and res["estimated_gpu_hours"] > a["max_gpu_hours"]:
                problem = f"{f}: declared GPU hours exceed the approved amount"
            if problem:
                errs.append(problem)
            else:
                good[a["type"]] = {"path": f, "sha256": self.sha(f)}
        missing = [t for t in need if t not in good]
        # An unusable approval only matters when nothing else satisfies that type.
        return good, ([f"human approval {t} is missing for these exact artifacts" for t in missing]
                      + errs if missing else [])

    def gate(self, project: str):
        """Evaluate whether GO is allowed from the current phase."""
        phase, head, errs = self.replay(project)
        if phase in TERMINAL:
            return dict(phase=phase, errors=errs + [f"project is {phase}"])
        errs = errs + self.artifact_errors(project, phase) + self.material_claim_errors(project)
        errs += self.signer_errors()
        subject = self.subject(project, phase)
        errs += self.ignored_errors([x["path"] for x in subject])
        digest = self.digest(project, phase, head, subject)
        audits, e = self.audits_for(project, phase, digest, subject)
        errs += e
        try:
            need, res = self.needed_approvals(project, phase)
            approvals, e = self.approvals_for(project, phase, digest, audits, need, res)
            errs += e
        except LabError as e:
            approvals = {}
            errs.append(str(e))
        return dict(phase=phase, head=head, subject=subject, digest=digest, audits=audits,
                    approvals=approvals, errors=list(dict.fromkeys(errs)))

    def ignored_errors(self, paths: list[str]) -> list[str]:
        """Audited files that Git ignores would be missing from every other checkout."""
        if not (self.root / ".git").exists():
            return []
        r = subprocess.run(["git", "-C", str(self.root), "check-ignore", "--no-index", "--stdin"],
                           input="\n".join(paths), capture_output=True, text=True)
        return [f"{f}: audited file is ignored by Git; store large data elsewhere and report its hash"
                for f in r.stdout.splitlines()]

    # ---------- history ----------
    def replay(self, project: str):
        """Return (phase, chain head hash, errors) from the transition chain."""
        phase, head, errs, active = self.order[0], GENESIS, [], {}
        for n, f in enumerate(self.files(f"decisions/{project}/*.json"), 1):
            try:
                t = self.load(f, "transition", project)
            except LabError as e:
                return phase, head, errs + [str(e)]
            bad = []
            if t["sequence"] != n or Path(f).name != f"{n:04d}-{t['decision']}.json":
                bad.append("sequence gap or wrong file name")
            if t["previous"] != head:
                bad.append("hash chain is broken")
            if t["from_phase"] != phase:
                bad.append(f"starts from {t['from_phase']} but the project is in {phase}")
            allowed = self.targets(phase, t["decision"])
            if t["to_phase"] not in allowed:
                bad.append(f"unauthorized transition {t['decision']} {phase} -> {t['to_phase']}")
            if bad:
                return phase, head, errs + [f"{f}: {b}" for b in bad]
            if t["decision"] == "GO":
                active[phase] = (f, t, head)
            elif t["decision"] == "PIVOT":
                keep = self.order.index(t["to_phase"])
                active = {p: v for p, v in active.items() if self.order.index(p) < keep}
            phase, head = t["to_phase"], self.sha(f)
        for p, (f, t, prev) in active.items():
            errs += [f"{f}: {e}" for e in self.past_gate_errors(project, p, t, prev)]
        return phase, head, errs

    def past_gate_errors(self, project, phase, t, prev) -> list[str]:
        errs, paths = [], {s["path"] for s in t["subject"]}
        for a in self.phases[phase]["required_artifacts"]:
            if a.replace("{p}", project) not in paths:
                errs.append(f"gate did not cover required artifact {a.replace('{p}', project)}")
        for s in t["subject"]:
            try:
                if self.sha(s["path"]) != s["sha256"]:
                    errs.append(f"{s['path']} changed after its gate passed")
            except LabError as e:
                errs.append(str(e))
        digest = self.digest(project, phase, prev, t["subject"])
        if t["gate_digest"] != digest:
            errs.append("gate digest does not match its subject")
        errs += self.audits_for(project, phase, digest, t["subject"])[1]
        for r in t["audits"] + t["approvals"]:
            try:
                if self.sha(r["path"]) != r["sha256"]:
                    errs.append(f"{r['path']} changed after its gate passed")
            except LabError as e:
                errs.append(str(e))
        try:
            need, res = self.needed_approvals(project, phase)
            errs += self.approvals_for(project, phase, digest, {a["path"]: a for a in t["audits"]}, need, res)[1]
        except LabError as e:
            errs.append(str(e))
        return errs

    def targets(self, phase: str, decision: str) -> list[str]:
        if phase in TERMINAL:
            return []
        if decision == "GO":
            i = self.order.index(phase) + 1
            return [self.order[i] if i < len(self.order) else "completed"]
        return {"PIVOT": self.phases[phase]["pivot_targets"], "NO-GO": ["closed"], "BLOCK": [phase]}[decision]

    # ---------- commands ----------
    def transition(self, project, decision, to, rationale, requested_by) -> str:
        self.require_project(project)
        phase, head, errs = self.replay(project)
        allowed = self.targets(phase, decision)
        to = to or (allowed[0] if len(allowed) == 1 else None)
        if to not in allowed:
            raise LabError(f"unauthorized transition {decision} {phase} -> {to}; permitted: {allowed or 'none'}")
        if requested_by not in ("research-director", PRINCIPAL):
            raise LabError("only the research-director or the principal-investigator may request a transition")
        rec = dict(gate_digest=None, subject=[], audits=[], approvals=[])
        if decision == "GO":
            g = self.gate(project)
            if g["errors"]:
                raise LabError("gate is closed:\n- " + "\n- ".join(g["errors"]))
            rec = dict(gate_digest=g["digest"], subject=g["subject"],
                       audits=list(g["audits"].values()), approvals=list(g["approvals"].values()))
        elif any("hash chain" in e or "sequence gap" in e or "unauthorized" in e or "schema" in e for e in errs):
            raise LabError("decision history is corrupt:\n- " + "\n- ".join(errs))
        n = len(self.files(f"decisions/{project}/*.json")) + 1
        rel = f"decisions/{project}/{n:04d}-{decision}.json"
        self.write_new(rel, dict(sequence=n, project=project, decision=decision, from_phase=phase, to_phase=to,
                                 previous=head, requested_by=requested_by, created_at=now(), rationale=rationale, **rec))
        return f"{rel}: {phase} -> {to}"

    def add_audit(self, project, type_, role, verdict, checks, findings, limitations) -> str:
        self.require_project(project)
        if role != self.cfg["audit_roles"][type_]:
            raise LabError(f"{type_} audits may only be issued by {self.cfg['audit_roles'][type_]}, not {role}")
        phase, head, errs = self.replay(project)
        if phase in TERMINAL:
            raise LabError(f"project is {phase}")
        if verdict == "PASS":
            errs = errs + self.artifact_errors(project, phase) + self.material_claim_errors(project)
            if errs:
                raise LabError("cannot record PASS while mechanical checks fail:\n- " + "\n- ".join(errs))
        elif not findings:
            raise LabError("a FAIL verdict needs at least one --finding")
        subject = self.subject(project, phase)
        if not subject:
            raise LabError("nothing to audit: no artifacts exist for this phase")
        digest = self.digest(project, phase, head, subject)
        stem = f"audits/{project}/{phase}-{type_}-{digest[:12]}"
        n = len(self.files(stem + "-*.json")) + 1
        rel = f"{stem}-{n:02d}.json"
        self.write_new(rel, dict(project=project, phase=phase, type=type_, auditor_role=role, created_at=now(),
                                 chain_head=head, gate_digest=digest, subject=subject, verdict=verdict,
                                 checks=checks, findings=findings, limitations=limitations))
        return rel

    def request_approval(self, project, type_, scope, max_paid, max_gpu_hours, currency) -> str:
        self.require_project(project)
        phase, head, errs = self.replay(project)
        if errs or phase in TERMINAL:
            raise LabError("\n- ".join(errs or [f"project is {phase}"]))
        subject = self.subject(project, phase)
        digest = self.digest(project, phase, head, subject)
        audits, e = self.audits_for(project, phase, digest, subject)
        if e:
            raise LabError("audits must pass before the PI is asked:\n- " + "\n- ".join(e))
        stem = f"decisions/{project}/approvals/{type_}-{digest[:12]}"
        rel = f"{stem}-{len(self.files(stem + '-*.json')) + 1:02d}.json"
        self.write_new(rel, dict(project=project, phase=phase, type=type_, gate_digest=digest,
                                 audits=list(audits.values()), max_paid=max_paid, max_gpu_hours=max_gpu_hours,
                                 currency=currency, scope=scope, created_at=now()))
        return rel

    def authorize(self, project, action) -> str:
        """Raise unless a signed approval for `action` covers the current state."""
        self.require_project(project)
        phase, head, errs = self.replay(project)
        if errs:
            raise LabError("project history is invalid:\n- " + "\n- ".join(errs))
        digests = set()
        if phase in self.phases:
            digests.add(self.digest(project, phase, head, self.subject(project, phase)))
        chain = [self.read_json(f) for f in self.files(f"decisions/{project}/*.json")]
        gos = [t for t in chain if t["decision"] != "BLOCK"][-1:]
        digests |= {t["gate_digest"] for t in gos if t["decision"] == "GO"}
        for f in self.files(f"decisions/{project}/approvals/*.json"):
            a = self.load(f, "approval", project)
            if a["type"] != action or a["gate_digest"] not in digests or self.approval_valid(f):
                continue
            if all(self.path(x["path"]).is_file() and self.sha(x["path"]) == x["sha256"] for x in a["audits"]):
                return (f"AUTHORIZED {action} by {f}: {a['scope']} "
                        f"(max {a['max_paid']} {a['currency']}, max {a['max_gpu_hours']} GPU hours)")
        raise LabError(f"{action} is not authorized for {project}: no valid signed approval covers the current state")

    def validate(self) -> list[str]:
        errs = self.signer_errors()
        known = set(self.projects())
        for top in ("evidence", "audits", "decisions", "literature", "hypotheses", "experiments", "results", "reviews"):
            for d in (self.root / top).iterdir() if (self.root / top).is_dir() else []:
                if d.is_dir() and d.name not in known:
                    errs.append(f"{top}/{d.name}: no research/{d.name}/project.json")
        for p in sorted(known):
            found = []
            try:
                rec = self.load(f"research/{p}/project.json", "project")
                if rec["id"] != p:
                    found.append("project.json id does not match its folder")
                for f in rec["legacy_records"]:
                    found += [f"{f}: {e}" for e in check_decision.check(self.read_json(f))]
                found += self.replay(p)[2] + self.knowledge(p)[3]
                for f in self.files(f"audits/{p}/*.json"):
                    a = self.load(f, "audit", p)
                    if a["auditor_role"] != self.cfg["audit_roles"][a["type"]]:
                        found.append(f"{f}: wrong auditor role {a['auditor_role']}")
                    if a["phase"] not in self.phases:
                        found.append(f"{f}: unknown phase")
                for f in self.files(f"decisions/{p}/approvals/*.json"):
                    self.load(f, "approval", p)
                    if self.path(f + ".sig").is_file() and self.approval_valid(f):
                        found.append(self.approval_valid(f))
                for folder, schema in (("gateway", "search-log"), ("documents", "document-log")):
                    for f in self.files(f"literature/{p}/{folder}/*.json"):
                        if self.load(f, schema, p)["id"] != Path(f).stem:
                            found.append(f"{f}: file name must equal its id")
                for f in self.files(f"experiments/{p}/*-resources.json"):
                    self.load(f, "resources", p)
                for f in self.files(f"results/{p}/**/run-manifest.json"):
                    self.load(f, "run-manifest", p)
            except LabError as e:
                found.append(str(e))
            errs += [f"[{p}] {e}" for e in found]
        return list(dict.fromkeys(errs))

    def append_only_errors(self, base: str) -> list[str]:
        r = subprocess.run(["git", "-C", str(self.root), "diff", "--name-status", "--no-renames", base, "--", *APPEND_ONLY],
                           capture_output=True, text=True)
        if r.returncode:
            raise LabError(f"git diff against {base} failed: {r.stderr.strip()}")
        return [f"append-only record was {'deleted' if ln[0] == 'D' else 'modified'}: {ln.split(chr(9), 1)[1]}"
                for ln in r.stdout.splitlines() if ln and ln[0] != "A" and not ln.endswith(".gitkeep")]

    def lifecycle_markdown(self) -> str:
        out = ["# Research Lifecycle", "", "Generated from `workflows/lifecycle.json` by `scripts/lab.py render-lifecycle`. Do not edit by hand.",
               "", "## Decisions", ""] + [f"- **{k}**: {v}." for k, v in self.cfg["decisions"].items()]
        out += ["", "Legacy `research-agent` decisions map as " + ", ".join(
            f"{k} → {v}" for k, v in self.cfg["legacy_decision_mapping"].items()) + "."]
        for i, p in enumerate(self.cfg["phases"], 1):
            nxt = self.targets(p["id"], "GO")[0]
            appr = p["human_approvals"] + (["GPU_EXPERIMENT if GPU-intensive", "PAID_API if paid"] if p["resources_file"] else [])
            out += ["", f"## {i}. {p['id']}", "", f"- Producers: {', '.join(p['producer_roles'])}",
                    f"- Entry: {'; '.join(p['entry_criteria'])}", f"- Exit: {'; '.join(p['exit_criteria'])}",
                    "- Required artifacts: " + ", ".join(f"`{a}`" for a in p["required_artifacts"]),
                    f"- Required audits: {', '.join(p['required_audits'])}",
                    f"- Human approvals to leave: {', '.join(appr) or 'none'}",
                    f"- Transitions: GO → {nxt}; PIVOT → {', '.join(p['pivot_targets']) or 'not available'}; NO-GO → closed; BLOCK → {p['id']}"]
        return "\n".join(out) + "\n"


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=Path(__file__).resolve().parent.parent)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate", help="validate every record in the repository")
    sub.add_parser("render-lifecycle", help="print the lifecycle document")
    a = sub.add_parser("check-append-only", help="reject edited or deleted records")
    a.add_argument("--base", required=True)

    def cmd(name, text):
        c = sub.add_parser(name, help=text)
        c.add_argument("--project", required=True)
        return c
    cmd("init-project", "register a project").add_argument("--title", required=True)
    cmd("status", "show the derived phase")
    cmd("gate", "explain what still blocks GO")
    c = cmd("hash", "print hashes for a verification record")
    c.add_argument("--claim", required=True)
    c = cmd("audit", "record an audit of the exact current artifacts")
    c.add_argument("--type", required=True, choices=["integrity", "statistics", "reproducibility"])
    c.add_argument("--role", required=True)
    c.add_argument("--verdict", required=True, choices=["PASS", "FAIL"])
    c.add_argument("--check", action="append", required=True)
    c.add_argument("--finding", action="append", default=[])
    c.add_argument("--limitation", action="append", required=True)
    c = cmd("request-approval", "write an unsigned approval request for the PI")
    c.add_argument("--type", required=True)
    c.add_argument("--scope", required=True)
    c.add_argument("--max-paid", type=float, default=0)
    c.add_argument("--max-gpu-hours", type=float, default=0)
    c.add_argument("--currency", default="GBP")
    c = cmd("transition", "record a GO, PIVOT, NO-GO or BLOCK decision")
    c.add_argument("--decision", required=True, choices=["GO", "PIVOT", "NO-GO", "BLOCK"])
    c.add_argument("--to")
    c.add_argument("--rationale", required=True)
    c.add_argument("--requested-by", required=True)
    cmd("authorize", "check a signed approval before a controlled action").add_argument("--action", required=True)
    return ap


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        lab = Lab(a.root)
        if a.cmd in ("validate", "check-append-only"):
            errs = lab.validate() if a.cmd == "validate" else lab.append_only_errors(a.base)
            if errs:
                raise LabError("\n".join(errs))
            print(f"PASS: {a.cmd}. Structure, hashes and signatures only; scientific truth is not assessed.")
        elif a.cmd == "render-lifecycle":
            print(lab.lifecycle_markdown(), end="")
        elif a.cmd == "init-project":
            rec = dict(id=a.project, title=a.title, created_at=now(), legacy_records=[])
            jsonschema.validate(rec, lab.schemas["project"])
            lab.write_new(f"research/{a.project}/project.json", rec)
            print(f"registered {a.project} in phase {lab.order[0]}")
        elif a.cmd in ("status", "gate"):
            lab.require_project(a.project)
            g = lab.gate(a.project)
            print(f"project: {a.project}\nphase: {g['phase']}\ngate digest: {g.get('digest', '-')}")
            if a.cmd == "gate" and g["errors"]:
                raise LabError("gate is closed:\n- " + "\n- ".join(g["errors"]))
            print(f"gate: {'closed, ' + str(len(g['errors'])) + ' item(s) open' if g['errors'] else 'open'}")
        elif a.cmd == "hash":
            claims, ev, _, _ = lab.knowledge(a.project)
            if a.claim not in claims:
                raise LabError(f"unknown or invalid claim {a.claim}")
            c = claims[a.claim]
            print(json.dumps(dict(claim_id=c["id"], claim_sha256=c["_sha"], evidence=[
                dict(id=i, sha256=ev[i]["_sha"]) for i in c["evidence_ids"] if i in ev]), indent=2))
        elif a.cmd == "audit":
            print("recorded " + lab.add_audit(a.project, a.type, a.role, a.verdict, a.check, a.finding, a.limitation))
        elif a.cmd == "request-approval":
            rel = lab.request_approval(a.project, a.type, a.scope, a.max_paid, a.max_gpu_hours, a.currency)
            print(f"wrote {rel} (unsigned)\nPI, after reading it, run:\n  ssh-keygen -Y sign -f ~/.ssh/xjj_research_pi -n {NAMESPACE} {rel}")
        elif a.cmd == "transition":
            print(lab.transition(a.project, a.decision, a.to, a.rationale, a.requested_by))
        elif a.cmd == "authorize":
            print(lab.authorize(a.project, a.action))
    except (LabError, FileExistsError, jsonschema.ValidationError) as e:
        print(f"REJECTED: {getattr(e, 'message', None) or e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
