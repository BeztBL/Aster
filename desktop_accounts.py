"""File-backed Codex profiles for the authenticated desktop host.

The host serializes calls to one DesktopAccounts instance. Only metadata leaves
this module through handle(). Credentials are bound to their profile and API
destination, and switch approval is bound to the reviewed files.
"""
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import time
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from compat import _tomllib


class AccountError(Exception):
    """Only fixed, non-sensitive codes may cross the desktop bridge."""


def _check(ok, code="conflict"):
    if not ok:
        raise AccountError(code)


def _json(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode("ascii")


def _date(epoch=None):
    value = datetime.now(timezone.utc) if epoch is None else datetime.fromtimestamp(epoch, timezone.utc)
    return value.isoformat().replace("+00:00", "Z")


def _digest(raw):
    return sha256(raw).hexdigest() if raw is not None else None


def _encode(raw):
    return base64.b64encode(raw).decode("ascii") if raw is not None else None


def _decode(blob):
    return base64.b64decode(blob, validate=True) if blob is not None else None


def _regular(path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    # Reject Windows junctions as well as POSIX symbolic links.
    _check(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
    _check(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
    return True


def _read(path):
    _regular(path.parent, directory=True)
    if not _regular(path):
        return None
    with path.open("rb") as f:
        data = f.read(8 * 1024 * 1024 + 1)
    _check(len(data) <= 8 * 1024 * 1024, "storage")
    return data


def _replace(path, contents):
    if contents is None:
        path.unlink(missing_ok=True)
        return
    _check(len(contents) <= 8 * 1024 * 1024, "storage")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staged = Path(stream.name)
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staged, path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


class _Changes:
    """Read consistently, check for intervening edits, roll back failed writes."""

    def __init__(self):
        self.before = {}
        self.pending = {}

    def read(self, path):
        if path not in self.before:
            self.before[path] = _read(path)
        return self.before[path]

    def load(self, path, default=None):
        raw = self.read(path)
        return default if raw is None else json.loads(raw)

    def set(self, path, raw):
        self.read(path)
        self.pending[path] = raw

    def fingerprint(self):
        return {path: _digest(raw) for path, raw in self.before.items()}

    def commit(self):
        _check(all(_read(path) == raw for path, raw in self.before.items()))
        written = []
        try:
            for path, raw in self.pending.items():
                if self.before[path] != raw:
                    _check(_read(path) == self.before[path])
                    _replace(path, raw)
                    written.append(path)
        except Exception:
            for path in reversed(written):
                try:
                    if _read(path) == self.pending[path]:
                        _replace(path, self.before[path])
                except (OSError, AccountError):
                    # Still try to recover the other files.
                    pass
            raise


def _name(raw):
    _check(isinstance(raw, str), "invalid_name")
    value = raw.strip()
    _check(len(value) <= 26 and all(c.isalnum() or c in " ._·()（）+-" for c in value)
           and not re.search(r"sk-|gh[opsu]_|github_pat_|eyJ|token|secret|password|bearer|api[ _-]?key|"
                             r"^acct-|[a-z0-9_-]{16}|\d{8}|\w\.[a-z]{2,}\b", value, re.I), "invalid_name")
    return value


def _model(raw):
    _check(isinstance(raw, str), "invalid_model")
    value = raw.strip()
    _check(not value or (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:_/@+-]{0,127}", value)
                         and not value.lower().startswith("sk-")), "invalid_model")
    return value


def _token(value):
    _check(isinstance(value, str) and re.fullmatch(r"[!-~]{1,2048}", value), "invalid_key")
    return value


def _address(raw):
    _check(isinstance(raw, str), "invalid_url")
    value = raw.strip()
    try:
        _check(len(value.encode()) <= 2048 and not re.search(r"[\\?#\s\x00-\x1f\x7f]", value), "invalid_url")
        parts = urlsplit(value)
        host = parts.hostname
        _check(host and not parts.username and "@" not in parts.netloc and "%" not in parts.netloc
               and not parts.netloc.endswith(":") and parts.port != 0, "invalid_url")
        _check(parts.scheme == "https" or
               (parts.scheme == "http" and host in ("localhost", "127.0.0.1", "::1")), "invalid_url")
        _check(re.fullmatch(r"[A-Za-z0-9._:-]+", host), "invalid_url")
        authority = "[" + host + "]" if ":" in host else host
        if parts.port is not None:
            authority += ":" + str(parts.port)
        _check(authority == parts.netloc.lower(), "invalid_url")
        path = parts.path.rstrip("/").removesuffix("/responses").rstrip("/")
        decoded = unquote(path, errors="strict")
        _check(not re.search(r"[\\\x00-\x1f\x7f]|(?:^|/)(?:sk-|gh[opsu]_|github_pat_|eyJ)", decoded, re.I)
               and not set(decoded.split("/")) & {".", ".."}
               and not decoded.endswith("/chat/completions"), "invalid_url")
        return parts.scheme + "://" + authority + path
    except ValueError:
        raise AccountError("invalid_url") from None


def _identity(raw, display=None):
    """Read local identity only. Codex performs all token validation and refreshes."""
    _check(isinstance(raw, bytes) and 0 < len(raw) <= 1024 * 1024, "no_login")
    try:
        tokens = json.loads(raw)["tokens"]
        access = tokens["access_token"]
        _check(isinstance(access, str) and access.strip(), "no_login")
        account = tokens.get("account_id")
        member = None
        if tokens.get("id_token"):
            payload = tokens["id_token"].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            details = claims.get("https://api.openai.com/auth", {})
            if display is not None:
                email = claims.get("email")
                if isinstance(email, str) and "@" in email:
                    local = email.split("@", 1)[0]
                    if len(local) >= 6 and local[:2].isalnum() and local[-2:].isalnum():
                        display.append(local[:2] + "···" + local[-2:])
            embedded = details.get("chatgpt_account_id")
            _check(not account or not embedded or account == embedded, "conflict")
            account = account or embedded
            # Different people can belong to one ChatGPT workspace. Never bind
            # their credentials to the same profile based on workspace ID alone.
            subject = details.get("chatgpt_user_id") or claims.get("sub") or claims.get("email")
            if isinstance(subject, str) and subject:
                member = _digest(subject.casefold().encode())
        _check(isinstance(account, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", account), "no_login")
        return [account, member]
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, RecursionError):
        raise AccountError("no_login") from None


def _parse(text):
    if not text.strip():
        return {}
    _check(_tomllib is not None, "python_required")
    try:
        return _tomllib.loads(text)
    except ValueError:
        raise AccountError("conflict") from None


def _settings(original, profile, token):
    """Overlay a small set of top-level keys and one private provider table.

    Check the semantic diff with a TOML parser before accepting an edit. A
    multiline/dotted/quoted setting we cannot safely change is left untouched.
    """
    text = (original or b"").decode("utf-8")
    config = _parse(text)
    provider = profile.get("apiProvider")
    settings, table = {}, ""
    if provider:
        settings["model_provider"] = provider
        if profile.get("apiModel"):
            settings["model"] = settings["review_model"] = _model(profile["apiModel"])
        values = dict(name="Custom API", base_url=_address(profile["apiBaseURL"]),
                      wire_api="responses", requires_openai_auth=False, experimental_bearer_token=token)
        providers = config.setdefault("model_providers", {})
        _check(isinstance(providers, dict) and provider not in providers)
        providers[provider] = values
        table = "\n[model_providers." + provider + "]\n" + "".join(
            k + " = " + json.dumps(v, ensure_ascii=False) + "\n" for k, v in values.items())
    else:
        if config.get("model_provider", "openai") != "openai":
            settings["model_provider"] = "openai"
        if config.get("cli_auth_credentials_store", "file") != "file":
            settings["cli_auth_credentials_store"] = "file"
    if not settings:
        return original, None
    head = "# Aster: " + profile["id"] + "\n"
    displaced = {}
    for key, value in settings.items():
        if key in config:
            pattern = r"""(?m)^[ \t]*(?:KEY|'KEY'|"KEY")[ \t]*=[^\n]*""".replace("KEY", key)
            match = re.search(pattern, text)
            _check(match)
            marker = "# Aster suspended [" + key + "]"
            _check(marker not in text)
            displaced[marker] = match[0]
            text = text[:match.start()] + marker + text[match.end():]
        config[key] = value
        head += key + " = " + json.dumps(value) + "\n"
    result = head + text + table
    if _tomllib:
        _check(_parse(result) == config)
    # Only a digest of the provider block is needed to reverse it.
    patch = dict(prefix=head, displaced=displaced, provider=provider,
                 tableSize=len(table), tableHash=_digest(table.encode()))
    return result.encode(), patch


def _restore(state, current):
    patch = state.get("patch")
    if not patch:
        return current
    original = _decode(state["config"])
    if _digest(current) == state["applied"]:
        return original
    # Permit edits to unrelated settings, but never discard an edited API
    # provider, credentials or model selection without the user's knowledge.
    _check(current is not None)
    text = current.decode("utf-8")
    parsed = _parse(text)
    _check(text.startswith(patch["prefix"]))
    text = text[len(patch["prefix"]):]
    if patch["provider"]:
        marker = "\n[model_providers." + patch["provider"] + "]\n"
        start = text.find(marker)
        end = start + patch["tableSize"]
        _check(start >= 0 and _digest(text[start:end].encode()) == patch["tableHash"])
        _check(not text[end:].strip() or text[end:].lstrip().startswith("["))
        prefix, suffix = text[:start], text[end:]
        if suffix and prefix and not prefix.endswith("\n"):
            prefix += "\n"
        text = prefix + suffix
    for marker, previous in patch["displaced"].items():
        _check(text.count(marker) == 1)
        text = text.replace(marker, previous)
    restored = _parse(text)
    if patch["provider"]:
        _check(patch["provider"] not in restored.get("model_providers", {}))
        _check(parsed.get("model_provider") == patch["provider"])
    return text.encode() if text or original is not None else None


class DesktopAccounts:
    """One instance per loopback server. Never return credentials to a view."""

    def __init__(self, data_dir: Path, codex_home: Path):
        self.base = Path(data_dir) / "Accounts"
        self.files = self.base / "accounts"
        self.registry = self.base / "accounts.json"
        self.activation = self.base / "desktop-activation.json"
        self.usage = self.base / "usage-cache.json"
        self.plans = self.base / "subscription-cache.json"
        self.auth = Path(codex_home) / "auth.json"
        self.config = Path(codex_home) / "config.toml"
        self.approval = None

    def _load(self, tx):
        for folder in (self.base, self.files):
            _regular(folder, directory=True)
        reg = tx.load(self.registry, {"accounts": [], "activeAccountID": None})
        ids = set()
        for row in reg["accounts"]:
            pid = row["id"]
            _check(re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", pid)
                   and pid.lower() not in ids, "storage")
            ids.add(pid.lower())
            if "apiProvider" in row and row["apiProvider"] is not None:
                _check(row["apiProvider"] == "aster-" + pid.replace("-", "").lower(), "unsupported")
        _check(not reg.get("activeAccountID") or reg["activeAccountID"].lower() in ids, "storage")
        return reg

    @staticmethod
    def _find(reg, pid):
        for row in reg["accounts"]:
            if row["id"] == pid:
                return row
        raise AccountError("missing")

    @staticmethod
    def _new(reg):
        row = dict(id=str(uuid4()), createdAt=_date())
        reg["accounts"].append(row)
        return row

    def _secret(self, row):
        return self.files / row["id"] / ("api-key" if row.get("apiProvider") else "auth.json")

    @staticmethod
    def _label(row):
        if row.get("apiProvider"):
            return _name(row.get("note") or "") or "Custom API"
        alias = _name(row.get("displayName") or "")
        return alias or "Codex " + row["id"][:6]

    def _snapshot(self, reg):
        accounts = []
        for row in reg["accounts"]:
            pid = row["id"]
            item = dict(id=pid, label=self._label(row), active=reg.get("activeAccountID") == pid,
                        kind="api" if row.get("apiProvider") else "account")
            for key in ("five", "week", "reset5", "reset7"):
                if type(row.get(key)) in (int, float):
                    item[key] = row[key]
            if row.get("plan") in ("free", "plus", "pro", "team", "business", "enterprise", "edu", "go"):
                item["plan"] = row["plan"].title()
            accounts.append(item)
        return dict(accounts=accounts, busy=False, canRestore=_regular(self.activation))

    def _key(self, tx, row):
        stored = tx.load(self._secret(row))
        _check(stored and stored.get("baseURL") == _address(row["apiBaseURL"]), "key_required")
        return _token(stored.get("token"))

    def _save(self, tx, reg, req):
        pid = req.get("id")
        if pid is not None:
            row = self._find(reg, pid)
            _check(row.get("apiProvider"), "unsupported")
            _check(pid != reg.get("activeAccountID"), "active")
        else:
            row = self._new(reg)
        name = _name(req.get("name", ""))
        model = _model(req.get("model", ""))
        url = _address(req.get("baseURL"))
        key = req.get("key", "")
        if key == "":
            _check(pid and row["apiBaseURL"] == url, "key_required")
            key = self._key(tx, row)
        else:
            key = _token(key)
        _check(name != key and not (len(key) >= 6 and key in name), "invalid_name")
        _check(model != key and not (len(key) >= 6 and key in model), "invalid_model")
        _check(len(key) < 6 or key not in unquote(url), "invalid_url")
        row.update(apiProvider="aster-" + row["id"].replace("-", "").lower(),
                   apiBaseURL=url, apiModel=model, displayName="Custom API", note=name)
        tx.set(self._secret(row), _json(dict(baseURL=url, token=key)))

    @staticmethod
    def _owner(row):
        return [row["accountID"], row.get("member")] if row.get("accountID") else None

    def _login(self, tx, reg, raw, name, capture):
        alias = []
        identity = _identity(raw, alias)
        name = _name(name)
        row = next((r for r in reg["accounts"] if self._owner(r) == identity), None)
        if row is None:
            row = self._new(reg)
            label = (alias[0] if alias else "Codex") + " " + row["id"][:6]
            row.update(accountID=identity[0], member=identity[1], displayName=label)
        if name:
            row["displayName"] = name
        if capture:
            state = tx.load(self.activation)
            if state:
                _check(self._matches(state, raw))
            if not state or not state.get("api"):
                reg["activeAccountID"] = row["id"]
                row["lastUsedAt"] = _date()
        tx.set(self._secret(row), raw)
        return self._finish(tx, reg)

    def import_login(self, auth_bytes: bytes, name=""):
        tx = _Changes()
        return self._login(tx, self._load(tx), auth_bytes, name, False)

    def _credential(self, tx, row):
        _check(not row.get("apiProvider"), "unsupported")
        raw = tx.read(self._secret(row))
        _check(_identity(raw) == self._owner(row))
        return raw

    def profile_auth(self, id):
        tx = _Changes()
        reg = self._load(tx)
        profile = self._find(reg, id)
        saved = self._credential(tx, profile)
        active = tx.read(self.auth)
        if active and self._same_owner(active, self._owner(profile)):
            return active
        return saved

    def refresh_auth(self, id, previous: bytes, updated: bytes):
        tx = _Changes()
        row = self._find(self._load(tx), id)
        _check(_identity(updated) == self._owner(row) == _identity(previous))
        saved = self._credential(tx, row)
        active = tx.read(self.auth)
        if active == previous:
            tx.set(self.auth, updated)
        else:
            _check(saved == previous and not self._same_owner(active, self._owner(row)))
        tx.set(self._secret(row), updated)
        tx.commit()

    @staticmethod
    def _same_owner(raw, identity):
        try:
            return identity is not None and _identity(raw) == identity
        except AccountError:
            return False

    def _matches(self, state, active):
        return (_digest(active) == state["liveHash"] or
                self._same_owner(active, state.get("owner")))

    def _cache(self, tx, pid, quota=None, plan=None):
        usage = tx.load(self.usage, {"entries": []})
        usage["entries"] = [x for x in usage["entries"] if x.get("profileID") != pid]
        plans = [x for x in tx.load(self.plans, []) if x.get("profileID") != pid]
        if quota:
            usage["entries"].append(dict(profileID=pid, usage=quota, fetchedAt=_date()))
        if plan:
            plans.append(dict(profileID=pid, value=dict(planType=plan)))
        tx.set(self.usage, _json(usage))
        tx.set(self.plans, _json(plans))

    def update_quota(self, id, limits: dict):
        tx = _Changes()
        reg = self._load(tx)
        row = self._find(reg, id)
        _check(not row.get("apiProvider") and isinstance(limits, dict), "quota_unavailable")
        fields = {300: ("five", "reset5", "fiveHourRemainingPercent", "fiveHourResetsAt"),
                  10080: ("week", "reset7", "remainingPercent", "resetsAt")}
        usage = {}
        for key, reset, _, _ in fields.values():
            row.pop(key, None)
            row.pop(reset, None)
        for name in ("primary", "secondary"):
            period = limits.get(name)
            if not isinstance(period, dict) or period.get("windowDurationMins") not in fields:
                continue
            key, reset, amount, date = fields[period["windowDurationMins"]]
            used = period.get("usedPercent")
            if type(used) not in (float, int) or not 0 <= used <= 100:
                continue
            row[key] = usage[amount] = round(100 - used)
            epoch = period.get("resetsAt")
            if type(epoch) is int and 0 < epoch < 32503680000:
                row[reset] = epoch
                usage[date] = _date(epoch)
        _check(usage, "quota_unavailable")
        if limits.get("planType") in ("free", "plus", "pro", "team", "business", "enterprise", "edu", "go"):
            row["plan"] = limits["planType"]
        self._cache(tx, id, usage, row.get("plan"))
        tx.set(self.registry, _json(reg))
        tx.commit()

    def _switch(self, tx, reg, pid):
        """Prepare a switch or restoration. Nothing is written during review."""
        state = tx.load(self.activation)
        config = tx.read(self.config)
        auth = tx.read(self.auth)
        if state:
            _check(state["id"] == reg["activeAccountID"] and self._matches(state, auth))
            original = _restore(state, config)
            initial_auth = _decode(state["auth"])
        else:
            _check(not (config or b"").startswith(b"# Aster: "))
            original = config
            initial_auth = auth

        # Keep token rotations from the live login, including while an API
        # configuration is active. Do not infer a login from an API credential.
        try:
            active_identity = _identity(auth)
        except AccountError:
            active_identity = None
        owner = next((r for r in reg["accounts"] if active_identity and self._owner(r) == active_identity), None)
        if self._same_owner(initial_auth, active_identity):
            initial_auth = auth
        if owner:
            tx.set(self._secret(owner), auth)
        if not state and reg.get("activeAccountID"):
            _check(owner and owner["id"] == reg["activeAccountID"])
        if pid == "restore":
            _check(state, "missing")
            target = next((r for r in reg["accounts"] if self._same_owner(initial_auth, self._owner(r))), None)
            if target:
                initial_auth = auth if target is owner else self._credential(tx, target)
            tx.set(self.auth, initial_auth)
            tx.set(self.config, original)
            reg["activeAccountID"] = target["id"] if target else None
            return dict(id=pid, label="Codex", kind="restore")

        target = self._find(reg, pid)
        _check(pid != reg.get("activeAccountID"), "active")
        review = dict(id=pid, label=self._label(target), kind="account")
        key = None
        if target.get("apiProvider"):
            key = self._key(tx, target)
            review.update(kind="api", baseURL=target["apiBaseURL"], model=target.get("apiModel", ""))
            live = auth
        else:
            live = auth if target is owner else self._credential(tx, target)
        configured, patch = _settings(original, target, key)
        try:
            live_id = _identity(live)
        except AccountError:
            live_id = None
        activation = dict(id=pid, api=key is not None, config=_encode(original), auth=_encode(initial_auth),
                          owner=live_id, liveHash=_digest(live), applied=_digest(configured), patch=patch)
        tx.set(self.activation, _json(activation))
        tx.set(self.auth, live)
        tx.set(self.config, configured)
        target["lastUsedAt"] = _date()
        reg["activeAccountID"] = pid
        return review

    def _finish(self, tx, reg, restoring=False):
        tx.set(self.registry, _json(reg))
        if restoring:
            tx.set(self.activation, None)
        tx.commit()
        return self._snapshot(reg)

    def handle(self, request: dict):
        try:
            return self._handle(request)
        except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError):
            raise AccountError("storage") from None

    def _handle(self, req):
        _check(isinstance(req, dict) and isinstance(req.get("action"), str), "invalid_request")
        action = req["action"]
        allowed = {"list": (), "save": ("id", "name", "baseURL", "key", "model"),
                   "capture": ("name",), "rename": ("id", "name"), "details": ("id",), "remove": ("id",),
                   "review": ("id",), "switch": ("id", "confirmation")}
        _check(action in allowed and set(req) <= {"action", *allowed[action]}, "invalid_request")
        pid = req.get("id")
        tx = _Changes()
        reg = self._load(tx)
        if action == "list":
            return self._snapshot(reg)
        if action == "capture":
            return self._login(tx, reg, tx.read(self.auth), req.get("name", ""), True)
        if action == "save":
            self._save(tx, reg, req)
        elif action == "rename":
            row = self._find(reg, pid)
            _check(not row.get("apiProvider"), "unsupported")
            alias = _name(req.get("name"))
            _check(alias, "invalid_name")
            row["displayName"] = alias
        elif action == "details":
            row = self._find(reg, pid)
            _check(row.get("apiProvider"), "unsupported")
            return dict(self._snapshot(reg), details=dict(id=pid, name=row.get("note") or "",
                        baseURL=_address(row["apiBaseURL"]), model=_model(row.get("apiModel") or "")))
        elif action == "remove":
            row = self._find(reg, pid)
            _check(pid != reg.get("activeAccountID"), "active")
            reg["accounts"].remove(row)
            tx.set(self._secret(row), None)
            self._cache(tx, pid)
        elif action == "review":
            self.approval = None
            snapshot = self._snapshot(reg)
            review = self._switch(tx, reg, pid)
            token = secrets.token_urlsafe(32)
            self.approval = pid, token, time.monotonic() + 120, tx.fingerprint()
            return dict(snapshot, review=dict(review, confirmation=token))
        elif action == "switch":
            approval, self.approval = self.approval, None
            _check(approval and approval[0] == pid and approval[1] == req.get("confirmation")
                   and time.monotonic() <= approval[2], "confirmation")
            self._switch(tx, reg, pid)
            _check(approval[3] == tx.fingerprint())
        return self._finish(tx, reg, restoring=pid == "restore")
