"""HTTP layer of the Academic Search Gateway: secret, rate gate, cache, retries.

Every outgoing request of every agent goes through RateGate.run, which holds one
per-user file lock for the whole request. The next request, to any source, starts
at least GLOBAL_INTERVAL seconds after the previous one finished.
"""
from __future__ import annotations

import base64
import contextlib
import datetime as dt
import email.utils
import fcntl
import hashlib
import http.client
import json
import os
import queue
import random
import re
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

GLOBAL_INTERVAL = 1.2      # seconds between any two requests, all sources together
MAX_ATTEMPTS = 6
BACKOFF_BASE, BACKOFF_CAP = 2.0, 30.0
MAX_WAIT = 300.0           # give up when a slot is further away than this
MAX_COOLDOWN = 86400.0     # longest Retry-After that is honoured
MAX_BODY = 10 * 1024 * 1024
TIMEOUT = 30               # seconds without any data
TOTAL_TIMEOUT = 90         # seconds for one whole exchange, so that a slow server cannot hold the lock
MAX_CALL_REQUESTS = 40     # requests of one gateway call, retries included
DAILY_REQUESTS = 1500      # per UTC day, all agents and sources together
DAILY_PER_SOURCE = 500
DAILY_LIMITS = {"documents": 200}  # exceptions to DAILY_PER_SOURCE
CACHE_VERSION = 2          # part of every cache key; older entries stay on disk but are not used
RETRYABLE = {408, 429, 500, 502, 503, 504}
REDIRECTS = {301, 302, 303, 307, 308}
USER_AGENT = "academic-search-gateway/1.0"
KEY_ENV = "S2_API_KEY"
LOGIN_ENV = ("OPENREVIEW_USERNAME", "OPENREVIEW_PASSWORD", "OPENREVIEW_TOKEN")
LOGIN_HELP = ("OpenReview serves reviews only to logged-in clients: set OPENREVIEW_USERNAME and OPENREVIEW_PASSWORD, "
              "or OPENREVIEW_TOKEN, in the environment")

# Per-user, not per-checkout: separate git worktrees must share one rate limit.
DEFAULT_HOME = Path.home() / ".cache/xjj-academic-gateway"


@dataclass(frozen=True)
class Host:
    name: str
    interval: float = GLOBAL_INTERVAL
    keyed: bool = False
    types: str = r"application/([\w.-]+\+)?json"  # accepted Content-Type of a successful response


HOSTS = {
    "s2": Host("api.semanticscholar.org", keyed=True),
    "arxiv": Host("export.arxiv.org", interval=3.0, types=r"(application/(atom\+)?xml|text/xml)"),  # arXiv API terms of use
    "openalex": Host("api.openalex.org"),
    "crossref": Host("api.crossref.org"),
    "openreview": Host("api2.openreview.net", interval=3.2),  # anonymous search allows 20 requests per minute
}


class GatewayError(Exception):
    """Message is safe to show: it never contains the key."""


class HttpFailure(GatewayError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_ms(t: float) -> str:
    """Millisecond form for request times, so that a log can show the spacing between requests."""
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---------- secret ----------
class Secret:
    """Holds the key; printing, formatting or pickling it does not reveal it."""
    __slots__ = ("_value",)

    def __init__(self, value: str):
        self._value = value

    def __repr__(self):
        return "Secret(***)"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("a Secret cannot be serialised")

    def reveal(self) -> str:
        return self._value

    def variants(self) -> set[str]:
        v = self._value
        return {v, urllib.parse.quote(v, safe=""), json.dumps(v)[1:-1], base64.b64encode(v.encode()).decode()}

    def redact(self, text: str) -> str:
        for v in self.variants():
            text = text.replace(v, "[REDACTED]")
        return text

    def found_in(self, data) -> bool:
        data = data.encode() if isinstance(data, str) else data
        return any(v.encode() in data for v in self.variants())


def load_key(env=os.environ) -> Secret | None:
    raw = env.get(KEY_ENV, "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"[\x21-\x7e]{8,}", raw):  # http.client would echo a malformed header value
        raise GatewayError(f"{KEY_ENV} is malformed (value withheld)")
    return Secret(raw)


@dataclass(frozen=True)
class Login:
    """OpenReview credentials: a token, or a user name and password."""
    username: Secret | None = None
    password: Secret | None = None
    token: Secret | None = None


def load_login(env=os.environ) -> Login | None:
    user, password, token = ((env.get(n) or "").strip() for n in LOGIN_ENV)
    token = token.removeprefix("Bearer ")
    if token:
        if not re.fullmatch(r"[\x21-\x7e]{8,}", token):
            raise GatewayError("OPENREVIEW_TOKEN is malformed (value withheld)")
        return Login(token=Secret(token))
    if not user and not password:
        return None
    if not (user and password):
        raise GatewayError("OPENREVIEW_USERNAME and OPENREVIEW_PASSWORD must be set together")
    return Login(Secret(user), Secret(password))


# ---------- requests ----------
@dataclass(frozen=True)
class Request:
    source: str
    url: str
    method: str = "GET"
    body: str | None = None
    login: bool = False              # send the OpenReview token
    clean: Callable | None = None    # clean(status, body): filter applied before hashing, caching and logging
    filter: str | None = None        # name and version of that filter


def make_request(source, path, params=None, body=None, **kw) -> Request:
    query = urllib.parse.urlencode(sorted((k, str(v)) for k, v in (params or {}).items() if v is not None))
    return Request(source, f"https://{HOSTS[source].name}{path}" + (f"?{query}" if query else ""),
                   "POST" if body is not None else "GET",
                   json.dumps(body, sort_keys=True) if body is not None else None, **kw)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would forward x-api-key to the redirect target."""

    def redirect_request(self, *a, **k):
        return None


def read_body(r, head, stop, limit):
    """Read at most `limit` bytes; stop early when `stop` is set."""
    size = head.get("content-length", "")
    size = int(size) if size.isdecimal() and "transfer-encoding" not in head else None
    data = b""
    while not stop.is_set() and (size or 0) <= limit and len(data) <= limit:
        chunk = r.read1(65536)
        if not chunk:
            break
        data += chunk
    if max(size or 0, len(data)) > limit:
        raise GatewayError(f"response is larger than {limit} bytes")
    if size is not None and len(data) < size:
        raise http.client.IncompleteRead(b"", size - len(data))
    return data


def within(total, work):
    """Return work(stop), or raise TimeoutError after `total` seconds however slowly data arrive."""
    done, stop = queue.Queue(), threading.Event()

    def run():
        try:
            done.put((work(stop), None))
        except BaseException as e:
            done.put((None, e))
    threading.Thread(target=run, daemon=True).start()
    try:
        result, error = done.get(timeout=total)
    except queue.Empty:
        stop.set()
        raise TimeoutError("the exchange took too long") from None
    if error:
        raise error
    return result


def plain(text: str) -> str:
    """Drop control, invisible and direction-changing characters, which could hide or disguise text."""
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C")


def _exchange(method, url, headers, body, timeout, stop):
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        r = opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        r = e
    with r:
        head = {k.lower(): v for k, v in r.headers.items()}
        return r.status, head, read_body(r, head, stop, MAX_BODY)


def send(method, url, headers, body, timeout=TIMEOUT, total=TOTAL_TIMEOUT):
    """Perform exactly one HTTP exchange within `total` seconds. Returns (status, lower-case headers, body)."""
    return within(total, lambda stop: _exchange(method, url, headers, body, timeout, stop))


def retry_after(value: str | None, now: float) -> float | None:
    """Seconds to wait, from either form of the Retry-After header."""
    if not value:
        return None
    try:
        s = float(value)
    except ValueError:
        try:
            s = email.utils.parsedate_to_datetime(value).timestamp() - now
        except (ValueError, TypeError):
            return None
    return min(max(s, 0.0), MAX_COOLDOWN) if s == s else None


def private_dir(path: Path):
    """Create a directory that only this user can open, or close an existing one to others."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.stat().st_mode & 0o077:
        path.chmod(0o700)


def write_atomic(path: Path, data: bytes):
    private_dir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# ---------- rate gate ----------
class RateGate:
    def __init__(self, home=DEFAULT_HOME, interval=GLOBAL_INTERVAL, max_wait=MAX_WAIT, clock=time.time, sleep=time.sleep):
        self.home, self.interval, self.max_wait = Path(home), interval, max_wait
        self.clock, self.sleep = clock, sleep
        self.state_file = self.home / "rate-state.json"

    @contextlib.contextmanager
    def _lock(self):
        private_dir(self.home)
        with open(self.home / "rate.lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)  # released by the OS if the process dies
            yield

    def _load(self, now):
        try:
            s = json.loads(self.state_file.read_text())
            s = {"last": float(s["last"]), "source_last": {k: float(v) for k, v in s["source_last"].items()},
                 "not_before": {k: float(v) for k, v in s["not_before"].items()},
                 "day": s.get("day"), "spent": {k: max(0, int(v)) for k, v in s.get("spent", {}).items()}}
        except FileNotFoundError:
            return {"last": 0.0, "source_last": {}, "not_before": {}, "day": None, "spent": {}}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # Unreadable state: assume a request to every source has just happened.
            s = {"last": now, "source_last": dict.fromkeys([*HOSTS, "documents"], now), "not_before": {}, "day": None, "spent": {}}
            self._save(s)
        if s["last"] > now or any(v > now for v in s["source_last"].values()):  # the clock went backwards
            s["last"] = min(s["last"], now)
            s["source_last"] = {k: min(v, now) for k, v in s["source_last"].items()}
            self._save(s)
        s["not_before"] = {k: v for k, v in s["not_before"].items() if now < v <= now + MAX_COOLDOWN}
        return s

    def _save(self, s):
        write_atomic(self.state_file, json.dumps(s).encode())

    def run(self, source, interval, ready, perform):
        """Return ready() if it is not None, else perform() once a slot is free.

        perform() returns (value, cooldown_seconds). ready() is re-checked under the
        lock, so identical concurrent requests are sent once.
        """
        deadline = self.clock() + self.max_wait
        while True:
            with self._lock():
                hit = ready()
                if hit is not None:
                    return hit
                now = self.clock()
                s = self._load(now)
                at = max(s["last"] + self.interval, s["source_last"].get(source, 0.0) + interval,
                         s["not_before"].get(source, 0.0))
                if now >= at:
                    self._spend(s, source, now)
                    self._stamp(s, source, now)  # survives a crash during the request
                    cooldown = 0.0
                    try:
                        value, cooldown = perform()
                        return value
                    finally:
                        end = self.clock()
                        if cooldown:
                            s["not_before"][source] = end + cooldown
                        self._stamp(s, source, end)
            if at > deadline:
                raise GatewayError(f"{source}: next request allowed only at {iso(at)}; try again then")
            self.sleep(at - now)

    @staticmethod
    def _spend(s, source, now):
        """Count one request against the daily budgets, or refuse it."""
        day = iso(now)[:10]
        if s["day"] != day:
            s["day"], s["spent"] = day, {}
        own = DAILY_LIMITS.get(source, DAILY_PER_SOURCE)
        if sum(s["spent"].values()) >= DAILY_REQUESTS or s["spent"].get(source, 0) >= own:
            raise GatewayError(f"{source}: the daily request budget is used up ({own} for this source, "
                               f"{DAILY_REQUESTS} in all); it resets at 00:00 UTC. Only the PI may raise it")
        s["spent"][source] = s["spent"].get(source, 0) + 1

    def _stamp(self, s, source, t):
        s["last"] = s["source_last"][source] = t
        self._save(s)


# ---------- cache ----------
class Cache:
    """Bodies are stored by content hash, so a refresh never destroys a logged response."""

    def __init__(self, home=DEFAULT_HOME):
        self.index, self.bodies = Path(home) / "cache/index", Path(home) / "cache/bodies"

    def get(self, key: str, newer_than: float):
        try:
            meta = json.loads((self.index / f"{key}.json").read_text())
            if meta["fetched"] <= newer_than:
                return None
            body = (self.bodies / meta["response_sha256"]).read_bytes()
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return (meta, body) if sha256(body) == meta["response_sha256"] else None

    def put(self, key: str, meta: dict, body: bytes):
        write_atomic(self.bodies / meta["response_sha256"], body)
        write_atomic(self.index / f"{key}.json", json.dumps(meta).encode())


# ---------- client ----------
class Client:
    def __init__(self, key: Secret | None, home=DEFAULT_HOME, gate=None, transport=send, rand=random.random,
                 login: Login | None = None, get_token=None):
        self.key, self.gate, self.cache = key, gate or RateGate(home), Cache(home)
        self.transport, self.rand = transport, rand
        self.login, self.get_token = login, get_token
        self.token = login.token if login else None
        self.start_call()

    def start_call(self):
        self.calls_left = MAX_CALL_REQUESTS

    @staticmethod
    def scope(req: Request) -> str:
        """Which kind of credential the request carries."""
        return "api-key" if HOSTS[req.source].keyed else "account" if req.login else "anonymous"

    def cache_key(self, req: Request) -> str:
        """Responses are never shared between accounts, credential kinds or filter versions."""
        who = None
        if req.login and self.login:
            who = sha256((self.login.username or self.login.token).reveal().encode())
        return sha256(json.dumps([CACHE_VERSION, req.method, req.url, req.body, self.scope(req), who, req.filter]).encode())

    def secrets(self) -> list[Secret]:
        return [s for s in (self.key, self.token, self.login and self.login.password) if s]

    def safe(self, text) -> str:
        text = str(text)
        for s in [*self.secrets(), *filter(None, [self.login and self.login.username])]:
            text = s.redact(text)
        return text

    def assert_clean(self, data, what: str):
        for s in self.secrets():
            if s.found_in(data):
                raise GatewayError(f"{what} contains {'the API key' if s is self.key else 'an OpenReview credential'}; refused")

    def _ensure_token(self, ready):
        """Log in at most once per process, in a rate-limited slot. The token is never stored on disk."""
        if self.token or ready():
            return
        if self.login is None:
            raise GatewayError(LOGIN_HELP)
        self.token = Secret(self.gate.run("openreview", HOSTS["openreview"].interval, lambda: None, lambda: (
            self.get_token(self.login.username.reveal(), self.login.password.reveal()), 0.0)))

    def fetch(self, req: Request, parse, trail: list, max_age: float, refresh=False):
        """Return parse(body). Every attempt, including failures, is appended to `trail`."""
        host = HOSTS[req.source]
        self.assert_clean(req.url + (req.body or ""), "request")
        if host.keyed and self.key is None:
            raise GatewayError(f"{KEY_ENV} is not set")
        start = self.gate.clock()
        cutoff = start if refresh else start - max_age
        attempt, hops, url, cache_key = 0, 0, req.url, self.cache_key(req)

        def ready():
            hit = self.cache.get(cache_key, cutoff)
            return ("hit", hit) if hit else None

        if req.login:
            self._ensure_token(ready)
        while True:
            hit = ready()
            if not hit and self.calls_left <= 0:
                raise GatewayError(f"{req.source}: this call used its budget of {MAX_CALL_REQUESTS} requests")
            kind, val = hit or self.gate.run(req.source, host.interval, ready, lambda: self._attempt(req, url, attempt))
            if kind == "hit":
                meta, body = val
                trail.append(self._entry(req, meta["url"], cache="hit", requested_at=iso_ms(start), http_status=meta["http_status"],
                                         fetched_at=meta["fetched_at"], response_sha256=meta["response_sha256"],
                                         response_bytes=len(body), content_type=meta["content_type"],
                                         received_sha256=meta["received_sha256"]))
                return parse(body)
            entry, body, target = val
            trail.append(entry)
            status = entry["http_status"]
            if kind == "refused":
                raise HttpFailure(f"{req.source}: {entry['error']}")
            if status == 200:
                try:
                    parsed = parse(body)
                except ValueError:
                    entry["error"] = "response body could not be parsed"
                else:
                    self.cache.put(cache_key, dict(url=url, method=req.method, http_status=200, bytes=len(body),
                                             auth_scope=entry["auth_scope"], filter=req.filter,
                                             content_type=entry["content_type"], received_sha256=entry["received_sha256"],
                                             fetched=self.gate.clock(), fetched_at=entry["fetched_at"],
                                             response_sha256=entry["response_sha256"]), body)
                    return parsed
            elif status in REDIRECTS:
                hops += 1
                p = urllib.parse.urlsplit(target or "")
                if req.method != "GET" or hops > 3 or p.scheme != "https" or p.netloc != host.name:
                    raise HttpFailure(f"{req.source}: refused redirect (HTTP {status})", status)
                url = target
                continue
            elif status is not None and status not in RETRYABLE:
                hint = "" if status not in (401, 403) else f"; check {KEY_ENV}" if host.keyed else \
                    f"; {LOGIN_HELP}" if req.source == "openreview" else ""
                raise HttpFailure(f"{req.source}: HTTP {status}{hint}: {entry['error']}", status)
            attempt += 1
            if attempt >= MAX_ATTEMPTS:
                raise HttpFailure(f"{req.source}: failed after {attempt} attempts, last: "
                                  f"{f'HTTP {status}' if status else ''} {entry['error'] or ''}".strip(), status)

    def _attempt(self, req, url, attempt):
        """One exchange. Returns (("miss" or "refused", (entry, body, redirect target)), cooldown)."""
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if req.body is not None:
            headers["Content-Type"] = "application/json"
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc != HOSTS[req.source].name:
            raise GatewayError(f"{req.source}: requests go only to its own host over HTTPS")
        if HOSTS[req.source].keyed:
            headers["x-api-key"] = self.key.reveal()
        if req.login:
            if req.source != "openreview":
                raise GatewayError("the OpenReview token may only be sent to OpenReview")
            headers["Authorization"] = f"Bearer {self.token.reveal()}"
        self.calls_left -= 1
        t = self.gate.clock()
        backoff = min(BACKOFF_CAP, BACKOFF_BASE * 2 ** attempt) * (1 + 0.25 * self.rand())
        entry = self._entry(req, url, cache="miss", requested_at=iso_ms(t))
        try:
            status, head, body = self.transport(req.method, url, headers, req.body.encode() if req.body is not None else None)
        except GatewayError:
            raise
        except (OSError, http.client.HTTPException, ValueError) as e:
            # Only the type is kept: exception text can quote headers.
            entry["error"] = f"network error ({type(getattr(e, 'reason', e)).__name__})"
            return ("miss", (entry, b"", None)), backoff
        self.assert_clean(body, "response")
        end = self.gate.clock()
        kind = re.fullmatch(r"\s*([\w.+-]+/[\w.+-]+)\s*(;.*)?", head.get("content-type", ""), re.S)
        kind = self.safe(kind[1].lower())[:100] if kind else None
        # The hash of what a logged-in client received could confirm a guess about private text, so it is left out.
        entry.update(http_status=status, fetched_at=iso_ms(end), content_type=kind,
                     received_sha256=None if req.login else sha256(body))
        try:
            if status == 200 and not re.fullmatch(HOSTS[req.source].types, kind or ""):
                raise GatewayError(f"refused a response of type {kind or 'unknown'}")
            if req.clean:
                body = req.clean(status, body)
        except GatewayError as e:  # nothing of the body is kept
            entry["error"] = str(e)
            return ("refused", (entry, b"", None)), 0.0
        entry.update(response_sha256=sha256(body), response_bytes=len(body))
        if status == 200:
            return ("miss", (entry, body, None)), 0.0
        if status in REDIRECTS:
            target = urllib.parse.urljoin(url, head.get("location", ""))
            self.assert_clean(target, "redirect")
            return ("miss", (entry, body, target)), 0.0
        entry["error"] = " ".join(body[:300].decode("utf-8", "replace").split())
        wait = retry_after(head.get("retry-after"), end)
        entry["retry_after_seconds"] = wait
        return ("miss", (entry, body, None)), (max(wait or 0.0, backoff) if status in RETRYABLE else 0.0)

    def _entry(self, req, url, **kw):
        return dict(method=req.method, url=url, body=json.loads(req.body) if req.body is not None else None,
                    authenticated=HOSTS[req.source].keyed or req.login, auth_scope=self.scope(req), filter=req.filter,
                    content_type=None, received_sha256=None, cache=None, requested_at=None, fetched_at=None, http_status=None,
                    response_sha256=None, response_bytes=None, retry_after_seconds=None, error=None) | kw
