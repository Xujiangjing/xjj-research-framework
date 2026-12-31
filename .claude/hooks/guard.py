#!/usr/bin/env python3
"""PreToolUse guard: keeps research records behind scripts/lab.py and roles apart.

This stops mistakes and casual bypass. It is not a sandbox: a determined shell
command can evade text matching. The sandbox in .claude/settings.json, CI and PI
signatures are the stronger layers.
"""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

AUDITORS = {"integrity": "research-integrity-auditor", "statistics": "statistics-reviewer",
            "reproducibility": "reproducibility-auditor"}
ADVISORY_READ_ONLY = {"research-advocate", "theory-researcher", "area-chair"}
LAB_ROLES = {*ADVISORY_READ_ONLY, "research-director", "literature-reviewer", "citation-tracer", "hypothesis-generator",
             "adversarial-reviewer", "experimental-designer", "experiment-engineer", *AUDITORS.values()}
RECORDS = ("audits/", "decisions/", "workflows/allowed_signers")
ENFORCEMENT = ("workflows/", "scripts/", "tests/", ".claude/", ".github/", "CLAUDE.md", "AGENTS.md")
GATEWAY_LOG = r"(\./)?literature/[^/\s]+/(gateway|documents)(/|$|\s)"
SECRET_ENVS = ("S2_API_KEY", "OPENREVIEW_PASSWORD", "OPENREVIEW_TOKEN")
# Commands that print a secret or the whole environment. ${S2_API_KEY:+set} is a safe presence test.
SHOWS_KEY = re.compile(r"\$\{?[#!]?(S2_API_KEY|OPENREVIEW_(PASSWORD|TOKEN))(?!:\+)|\bprintenv\b|"
                       r"\b(python3?|perl|ruby|node)\b.*\b(environ|getenv|process\.env|ENV)\b|"
                       r"(^|[;&|(\n])\s*(env|export(\s+-p)?|set|(declare|typeset)\s+-[px]+)\s*($|[;&|>)\n])", re.S)
SCHOLARLY_API = (r"(api\.semanticscholar\.org|api2?\.openreview\.net|export\.arxiv\.org|arxiv\.org/api/|"
                 r"api\.openalex\.org|api\.crossref\.org)")
# A download piped or substituted into an interpreter, even one that only parses it: malware does the same.
FETCH = r"(?:(?<![\w'\"./-])|(?<=-c ['\"]))(?:[\w./-]*/)?(?:curl|wget)\s"
INTERPRETER = r"(?:[\w./-]*/)?(?:(?:ba|z|da|k)?sh|python[\d.]*|perl|ruby|node|osascript)(?![\w./-])"
RUNS_DOWNLOAD = re.compile(
    FETCH + r"(?:(?!&&|\|\|)[^;\n])*(?<!\|)\|&?\s*(?:(?:sudo|env|exec|command|nohup|xargs|\w+=\S*|-\S+)\s+)*" + INTERPRETER +
    r"|(?:\b(?:eval|source)|(?<![\w./-])" + INTERPRETER + r"|(?:^|[;&|\n])\s*\.)\s[^;|\n]*(?:<\(|\$\(|`)\s*(?:[\w./-]*/)?(?:curl|wget)\s")
WRITE = re.compile(r">|\b(tee|rm|mv|cp|ln|dd|truncate|touch|patch|install|rsync|unlink)\b|\bsed\b.*\s-i|"
                   r"\b(python3?|perl|ruby|node)\b\s+(-c|-e|-)|\bgit\s+(checkout|restore|reset|clean|rm|stash)\b")


# Commands that need the PI's click, whoever runs them.
BEFORE = (r"(?:^|[;&|(\n`]|-c\s*['\"]|-(?:exec|ok)(?:dir)?\s|\b(?:do|then|else|sudo|xargs|env|exec|command|nohup|time)\s)"
          r"\s*(?:-\S+\s+|\w+=\S*\s+)*(?:[\w.~/-]*/)?")
NEEDS_PI = (
    (re.compile(BEFORE + r"(?:rm|rmdir|unlink|srm)\s|\bfind\b[^;|\n]*\s-delete\b|"
                r"\bgit\b[^;&|\n]*\s(?:clean|rm|reset\s[^;&|\n]*--hard)\b"), "This deletes files."),
    (re.compile(BEFORE + r"(?:chmod|chown|chgrp|chflags|xattr\s+-\w*[cdw]\w*)\s"), "This changes permissions or file attributes."),
    (re.compile(r"\b(?:pip3?|uv|pipx|npm|pnpm|yarn|brew|conda|cargo|gem)\b[^;&|\n]*\s(?:install|uninstall|add|remove|sync|upgrade)\b|" +
                BEFORE + r"(?:npx|uvx)\s"), "This installs or removes software. It fails in the sandbox; the PI can run it with the ! prefix."),
    (re.compile(BEFORE + INTERPRETER + r"\s[^;&|\n]*\b(?:experiments|results)/"), "This runs experiment code."),
)
# What the research roles may run. Everything else is refused.
PLAIN = set("ls cat head tail grep rg find wc sort uniq cut tr sed jq diff cmp comm stat file du date shasum echo printf pwd "
            "test [ [[ true false mkdir touch cp mv tee basename dirname realpath nl column paste mktemp sleep".split())
ASKED = {"rm", "rmdir", "unlink", "chmod", "pip", "pip3"}
GIT_READ = {"status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "add"}
RUNS_OTHER = re.compile(r"^(-exec|-ok|-fprint|--pre(=|$)|--compress-prog|--ext-diff|--hostname-bin)")
OPERATORS = ";&|<>()\n"
CODE = (".py", ".pyc", ".so", ".ini", ".toml", ".cfg")
ONLY = ("Research roles run only plain commands and committed scripts (.venv/bin/python scripts/<name>.py). "
        "See \"What research roles may run\" in docs/USER_GUIDE.md. Refused: ")


def not_committed(root: Path, script: str):
    """Say why `script`, or code that it could import from its folder, is not exactly what was committed."""
    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args], capture_output=True, text=True, timeout=8)
    if git("ls-files", "--error-unmatch", "--", script).returncode:
        return f"{script} is not committed"
    state = git("status", "--porcelain", "-z", "--untracked-files=all", "--ignored", "--", str(Path(script).parent))
    if state.returncode:
        return "git could not check the script"
    for line in state.stdout.split("\0"):
        if line.endswith(CODE) and "__pycache__/" not in line:
            return f"{line[3:]} differs from what was committed"
    return None


def python_call(args, base: Path, root: Path):
    """Return why this Python call is refused, or None."""
    while args and args[0] in ("-I", "-B", "-u", "-E", "-s"):
        args = args[1:]
    if args in (["-V"], ["--version"]):
        return None
    if args[:2] == ["-m", "pytest"]:
        if base != root or not all(re.fullmatch(r"-[qxv]+|--tb=\w+|tests(/\w+\.py(::\w+)?)?", a) for a in args[2:]):
            return "pytest may only run tests/ from the repository root"
        # With -m, Python and pytest also load files from the repository root.
        loose = [f.name for f in root.iterdir() if f.suffix in CODE]
        return next(filter(None, (not_committed(root, s) for s in ("tests/test_lab.py", *loose))), None)
    if not args or args[0].startswith("-"):
        return "inline or piped code, or a module"
    try:
        script = (base / args[0]).resolve().relative_to(root).as_posix()
    except ValueError:
        return f"{args[0]} is outside the repository"
    return not_committed(root, script) if script.endswith(".py") else f"{script} is not a Python script"


def split_commands(cmd: str):
    """Split a shell command into simple commands (lists of words) without redirections. Raise ValueError if unsure."""
    if re.search(r"\$\(|`|<\(|>\(|=\(|<<|\$'|\$\{\(", cmd):
        raise ValueError("command substitution or a here-document. Write files with the Write tool")
    if re.search(r"(['\"])[;&|<>()\n]+\1|\\[;&|<>()]", cmd):
        raise ValueError("a quoted shell operator, which this check cannot tell from a real one")
    lex = shlex.shlex(cmd.replace("\\\n", " "), posix=True, punctuation_chars=OPERATORS)
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    parts, target = [[]], False
    for t in lex:
        if t and set(t) <= set(OPERATORS):
            target = bool(set(t) & set("<>"))
            if target and t not in (">", ">>", "<", ">&", "&>", "&>>", ">|"):
                raise ValueError(f"the operator {t!r}")
            if not target:
                parts.append([])
            elif parts[-1] and re.fullmatch(r"\d", parts[-1][-1]):
                parts[-1].pop()  # the 2 of 2>
        elif target:
            target = False
        else:
            parts[-1].append(t)
    for words in parts:
        while words and words[0] in ("if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "done", "fi"):
            words = words[1:]
        if words:
            yield words


def role_shell(cmd: str, base: Path, root: Path):
    """Decide a research role's shell command: None, or (decision, reason)."""
    root, base, ask = root.resolve(), base.resolve(), None
    venv = {str(root / ".venv/bin/python"), str(root / ".venv/bin/python3")}
    try:
        commands = list(split_commands(cmd))
    except ValueError as e:
        return "deny", f"{ONLY}{e}."
    for name, *args in commands:
        why = None
        if name == "for":
            if not args or not re.fullmatch(r"[a-z]\w*", args[0]) or args[0].endswith("path"):
                why = "this loop variable; use a short lower-case name"
        elif name == "cd":
            if len(args) != 1 or (base / args[0]).resolve() != root:
                why = "cd to anywhere but the repository root; use full paths"
            base = root
        elif name in ("python", "python3") or os.path.normpath(base / name) in venv:
            why = python_call(args, base, root)
        elif name == "git":
            args = args[1:] if args[:1] == ["--no-pager"] else args
            if not args or args[0].startswith("-"):
                why = "git options before the subcommand"
            elif args[0] not in GIT_READ:
                ask = "This git command changes the repository. A commit also makes scripts runnable by research roles."
        elif name in ASKED or (name == "uv" and args[:1] == ["pip"]):
            ask = "This deletes files, changes permissions or handles packages."
        elif name not in PLAIN:
            why = name
        if not why and name in PLAIN | {"git"} and any(RUNS_OTHER.match(a) for a in args):
            why = "an option that starts another program or writes a file"
        if why:
            return "deny", f"{ONLY}{why}."
    return ("ask", ask + " The PI must approve it.") if ask else None


def decide(event: dict, root: Path):
    """Return None to stay silent, or (decision, reason)."""
    agent, tool = event.get("agent_type") or "", event.get("tool_name", "")
    data = event.get("tool_input") or {}
    text = json.dumps(data, ensure_ascii=False)
    for name in SECRET_ENVS:
        secret = os.environ.get(name, "").strip()
        if secret and secret in text:
            return "deny", f"This call contains the value of {name}. Never write it anywhere."
    # Profiles restrict the tool set. Also fail closed on any other tool routed here.
    if agent in ADVISORY_READ_ONLY and tool not in ("Read", "Grep", "Glob"):
        return "deny", f"{agent} may only read its assigned advisory packet."
    if tool in ("Write", "Edit", "NotebookEdit"):
        raw = data.get("file_path") or data.get("notebook_path") or ""
        try:
            rel = (Path(event.get("cwd") or root) / raw).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return None
        low = rel.lower()  # macOS file names are case-insensitive
        if low.startswith("knowledge/cards/"):
            if agent in LAB_ROLES and agent != "research-director":
                return "deny", "Return memory proposals to the research director."
            if tool != "Write" or (root / rel).exists():
                return "deny", "Memory cards are append-only. Use a fresh ID."
        if re.match(GATEWAY_LOG, low):
            return "deny", f"{rel} is a gateway log. Only the gateway scripts write it."
        if low.startswith(RECORDS):
            return "deny", f"{rel} is a protected record. Use scripts/lab.py; only the PI edits the trust root."
        if agent in LAB_ROLES and low.startswith(tuple(e.lower() for e in ENFORCEMENT)):
            return "deny", f"{agent} may not change enforcement files ({rel})."
        return None
    if tool not in ("Bash", "Monitor"):
        return None
    cmd = data.get("command", "")
    if re.search(r"ssh-keygen\b.*-Y\s*sign", cmd, re.S):
        return "deny", "Only the Principal Investigator signs approvals, in their own terminal."
    if SHOWS_KEY.search(cmd):
        return "deny", "This could print S2_API_KEY or an OpenReview credential. To test whether one is set, use ${S2_API_KEY:+set}."
    if re.search(r"\b(curl|wget|http|https|python3?\s+-c?)\s.*" + SCHOLARLY_API, cmd, re.S | re.I):
        return "deny", "All agents share one rate limit for scholarly APIs. Use scripts/academic_search.py."
    if RUNS_DOWNLOAD.search(re.sub(r"\\\n|(?<=\|)\s*\n", " ", cmd)):
        return "deny", ("Never feed a download straight to an interpreter. Save it to a file and inspect it; "
                        "read JSON with jq.")
    for m in re.finditer(r"lab\.py\b([^;&|\n]*)", cmd):
        args = m.group(1)
        if re.search(r"(^|\s)audit(\s|$)", args.split("--check")[0]):
            kind = re.search(r"--type[ =]+(\w+)", args)
            need = AUDITORS.get(kind.group(1)) if kind else None
            if not need or agent != need:
                return "deny", f"This audit must be issued by the {need or 'matching auditor'} agent, not {agent or 'the main session'}."
        if re.search(r"(^|\s)transition(\s|$)", args) and agent not in ("", "research-director"):
            return "deny", f"{agent} may not record transitions."
    quiet = re.sub(r"\d?>\s*/dev/null|\d?>&\d", "", cmd)
    # Running the tests or the gateway is not an edit of tests/ or scripts/. Arguments stay visible to the checks below.
    quiet = re.sub(r"\S*python\S*\s+-m\s+pytest\b", "", quiet)
    quiet = re.sub(r"\S*python\S*\s+\S*scripts/(academic_search|document_gateway)\.py", "", quiet)
    if re.search(GATEWAY_LOG, quiet, re.I) and WRITE.search(quiet):
        return "deny", "Gateway logs are written only by the gateway scripts."
    if "knowledge/cards/" in quiet.lower() and WRITE.search(quiet):
        return "deny", "Use Write for a new memory card. Keep existing cards intact."
    touched = RECORDS + (ENFORCEMENT if agent in LAB_ROLES else ())
    if any(re.search(r"(^|[\s'\"/=>])" + re.escape(t), quiet, re.I) for t in touched):
        without_lab = re.sub(r"\S*python\S*\s+\S*scripts/lab\.py[^;&|\n]*", "", quiet)
        if WRITE.search(without_lab) and any(t in without_lab for t in touched):
            return "deny", "Shell writes to protected records or enforcement files are blocked. Use scripts/lab.py."
    leaves = data.get("dangerouslyDisableSandbox") or data.get("allowed_domains")
    if leaves and agent in LAB_ROLES:
        return "deny", "Research roles may not leave the sandbox or open the network. Use the gateway scripts."
    verdict = role_shell(cmd, Path(event.get("cwd") or root), root) if agent in LAB_ROLES else None
    if verdict and verdict[0] == "deny":
        return verdict
    if leaves:
        return "ask", "This asks to leave the sandbox or to open the network. The PI must approve it."
    if re.search(r"\bgit\b[^;&|\n]*\bpush\b", cmd):
        return "ask", "Pushing publishes work outside this machine. The PI must approve it."
    for pattern, why in NEEDS_PI:
        if pattern.search(cmd):
            return "ask", why + " The PI must approve it."
    return verdict


def main() -> int:
    try:
        event = json.load(sys.stdin)
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
        result = decide(event, root)
    except Exception as e:  # fail closed
        print(f"Research guard could not evaluate this call: {e}", file=sys.stderr)
        return 2
    if result:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
              "permissionDecision": result[0], "permissionDecisionReason": result[1]}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
