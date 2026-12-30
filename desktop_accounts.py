"""File-backed Codex profiles for the authenticated desktop host.

The host serializes calls to one DesktopAccounts instance. Only metadata leaves
this module through handle(). Credentials are bound to their profile and API
destination, and switch approval is bound to the reviewed files.
"""
import base64
from collections import Counter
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
from codex_attribution import codex_account_id, public_account_key


class AccountError(Exception):
    """Only fixed, non-sensitive codes may cross the desktop bridge."""


# Do not pass arbitrary provider strings to the browser or infer a tier from
# the quota size. Store the canonical CLI value and format only for display.
_PLAN_LABELS = {
    "free": "Free", "go": "Go", "plus": "Plus", "pro": "Pro",
    "prolite": "Pro100", "promax": "Pro Max", "team": "Team",
    "business": "Business", "enterprise": "Enterprise", "edu": "Edu",
}


def plan_type(value):
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    if key in ("pro_lite", "pro-lite", "pro lite", "pro100", "pro_100", "pro-100", "pro 100"):
        return "prolite"
    if key in ("pro_max", "pro-max", "pro max"):
        return "promax"
    return key if key in _PLAN_LABELS else None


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


def login_stamp(raw):
    """Compare validated logins locally, ignoring formatting and timestamps."""
    tokens = json.loads(raw)["tokens"]
    refresh = tokens.get("refresh_token")
    return _digest(_json([tokens["access_token"], refresh if isinstance(refresh, str) else None]))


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
            # An external client can replace an earlier file while the
            # remaining files are being committed. Never report that switch
            # as successful, or overwrite the external edit during rollback.
            _check(all(_read(path) == raw for path, raw in self.pending.items()))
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
        payload = json.loads(raw)
        key = payload.get("OPENAI_API_KEY")
        _check(key is None or (isinstance(key, str) and not key.strip()), "no_login")
        tokens = payload["tokens"]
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


def _signed_out(raw):
    """Only recognize missing files and known, empty sign-out placeholders."""
    if raw is None:
        return True
    if not isinstance(raw, bytes) or len(raw) > 1024 * 1024:
        return False
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    if not isinstance(payload, dict) or set(payload) - {"OPENAI_API_KEY", "tokens", "auth_mode", "last_refresh"}:
        return False
    if any(payload.get(key) is not None and not isinstance(payload[key], str)
           for key in ("auth_mode", "last_refresh")):
        return False
    api_key = payload.get("OPENAI_API_KEY")
    if api_key is not None and (not isinstance(api_key, str) or api_key.strip()):
        return False
    tokens = payload.get("tokens")
    if tokens is None:
        return True
    if not isinstance(tokens, dict) or set(tokens) - {"account_id", "id_token", "access_token", "refresh_token"}:
        return False
    return not any(v is not None and (not isinstance(v, str) or v.strip()) for v in tokens.values())


def _parse(text):
    if not text.strip():
        return {}
    _check(_tomllib is not None, "python_required")
    try:
        return _tomllib.loads(text)
    except ValueError:
        raise AccountError("conflict") from None


def _matches_route(config, row):
    """Check the default CLI profile too. It can override top-level settings."""
    name = config.get("profile")
    overrides = {}
    if name is not None:
        profiles = config.get("profiles")
        if not isinstance(name, str) or not isinstance(profiles, dict):
            return False
        overrides = profiles.get(name)
        if not isinstance(overrides, dict):
            return False

    def setting(key, default=None):
        return overrides.get(key, config.get(key, default))

    provider = row.get("apiProvider")
    if setting("model_provider", "openai") != (provider or "openai"):
        return False
    if provider:
        return not row.get("apiModel") or setting("model") == row["apiModel"]
    # A subscription uses a file login and the built-in OpenAI route.
    # Don't redirect it through a hand-configured OpenAI-compatible gateway.
    providers = setting("model_providers", {})
    return (setting("cli_auth_credentials_store", "file") == "file"
            and setting("forced_login_method") in (None, "chatgpt")
            and setting("chatgpt_base_url") in (None, "https://chatgpt.com/backend-api",
                                                "https://chatgpt.com/backend-api/")
            and setting("openai_base_url") in (None, "https://api.openai.com/v1", "https://api.openai.com/v1/")
            and isinstance(providers, dict) and "openai" not in providers)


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
        _check(_matches_route(config, profile))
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
    _check(_matches_route(config, profile))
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
    expected = _parse(text)
    # Codex can insert top-level settings before the Aster comment or
    # between its lines. Remove only the exact lines saved at activation.
    head = patch["prefix"]
    if patch["provider"]:
        _check(expected.get("model_provider") == patch["provider"])
    _check(text.count(head.partition("\n")[0]) == 1)
    cursor = 0
    for line in head.splitlines():
        match = re.compile("^" + re.escape(line) + r"\r?\n", re.M).search(text, cursor)
        _check(match is not None)
        cursor = match.start()
        # An unfinished multiline string or array can contain lookalike lines.
        _parse(text[:cursor])
        text = text[:cursor] + text[match.end():]
    for key, value in _parse(head).items():
        _check(expected.pop(key, None) == value)
    if patch["provider"]:
        provider = patch["provider"]
        marker = re.search(r"\r?\n" + re.escape("[model_providers." + provider + "]") + r"\r?\n", text)
        _check(marker is not None)
        # The saved table always uses LF. A Windows editor can rewrite the
        # line endings, so measure in LF characters but splice the raw text.
        start = end = marker.start()
        remaining = patch["tableSize"]
        while remaining > 0:
            lf = text.find("\n", end)
            _check(lf >= 0)
            remaining -= len(text[end:lf + 1].replace("\r\n", "\n"))
            end = lf + 1
        table = text[start:end].replace("\r\n", "\n")
        _check(remaining == 0 and _digest(table.encode()) == patch["tableHash"])
        providers = expected.get("model_providers")
        _check(isinstance(providers, dict) and providers.pop(provider, None) ==
               _parse(table)["model_providers"][provider])
        prefix, suffix = text[:start], text[end:]
        if suffix and prefix and not prefix.endswith("\n"):
            prefix += "\r\n" if text.startswith("\r\n", start) else "\n"
        text = prefix + suffix
    for marker, previous in patch["displaced"].items():
        _check(text.count(marker) == 1)
        # Older and current overlays save the original CR with the line.
        if previous.endswith("\r") and marker + "\r\n" in text:
            previous = previous[:-1]
        text = text.replace(marker, previous)
        expected.update(_parse(previous + "\n"))
    restored = _parse(text)
    # Aster's table can be the sole reason TOML created this parent.
    if patch["provider"] and not providers and "model_providers" not in restored:
        del expected["model_providers"]
    _check(restored == expected)
    return text.encode() if text or original is not None else None


class DesktopAccounts:
    """One instance per loopback server. Never return credentials to a view."""

    _periods = {300: ("five", "reset5", "fiveHourRemainingPercent", "fiveHourResetsAt"),
                10080: ("week", "reset7", "remainingPercent", "resetsAt")}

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
        self.apply_with_restart = None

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

    @staticmethod
    def _timestamp(value):
        if isinstance(value, str):
            try:
                return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
            except (ValueError, OverflowError, OSError):
                pass
        return None

    def system_proxy(self):
        """Only forward the explicit proxy preference to the isolated CLI."""
        try:
            config = _parse((_read(self.config) or b"").decode("utf-8"))
            features = config.get("features", {})
            flag = features.get("respect_system_proxy", config.get("respect_system_proxy"))
            return flag if isinstance(flag, bool) else None
        except (AccountError, OSError, AttributeError, ValueError):
            return None

    def _current(self, row, item):
        # The registry records the last selection. A manual login or provider
        # edit can invalidate it without notifying this dashboard.
        try:
            raw = _read(self.config)
            if row.get("apiProvider"):
                state = _Changes().load(self.activation)
                if not state or not state.get("api") or state.get("id") != row["id"]:
                    return False
                if _digest(raw) == state["applied"] and _tomllib is None:
                    return True
                # Verify the managed API table, allowing unrelated Codex edits.
                _restore(state, raw)
            else:
                active = _read(self.auth)
                if not self._same_owner(active, self._owner(row)):
                    return False
                if row.get("supersededLogin") == login_stamp(active):
                    item["needsActivation"] = True
                    return False
            return _matches_route(_parse((raw or b"").decode("utf-8")), row)
        except (AccountError, OSError, AttributeError, KeyError, TypeError, ValueError):
            return False

    def _snapshot(self, reg):
        # A quota update while switch confirmation is open must not change the
        # reviewed registry. Keep volatile readings in the existing usage cache.
        try:
            cache = _Changes().load(self.usage, {"entries": []})
            entries = {entry["profileID"]: entry for entry in cache["entries"]}
        except (AccountError, OSError, TypeError, KeyError, ValueError):
            entries = {}
        try:
            # Older usage caches may have a quota but no plan. The subscription
            # cache uses the same local profile ID, never the workspace ID.
            saved = _Changes().load(self.plans, [])
            plans = {p["profileID"]: plan_type(p["value"].get("planType")) for p in saved
                     if isinstance(p, dict) and isinstance(p.get("value"), dict)}
        except (AccountError, OSError, TypeError, KeyError, ValueError):
            plans = {}
        counts = Counter(codex_account_id(row.get("accountID")) for row in reg["accounts"]
                         if not row.get("apiProvider"))
        accounts = []
        now = time.time()
        for row in reg["accounts"]:
            pid = row["id"]
            is_api = bool(row.get("apiProvider"))
            selected = reg.get("activeAccountID") == pid
            item = dict(id=pid, label=self._label(row), kind="api" if is_api else "account", canRemove=True)
            item["active"] = selected and self._current(row, item)
            if item["kind"] == "account":
                aid = codex_account_id(row.get("accountID"))
                if aid and counts[aid] == 1:
                    item["usageKey"] = public_account_key("acct:" + aid)
                entry = entries.get(pid, {})
                usage = entry.get("usage")
                if not isinstance(usage, dict):
                    usage = {}
                fetched = self._timestamp(entry.get("fetchedAt"))
                item.update(fetchedAt=fetched, stale=fetched is None or not 0 <= now - fetched < 65)
                for key, reset, amount, date in self._periods.values():
                    left = usage.get(amount) if entry else row.get(key)
                    deadline = self._timestamp(usage.get(date)) if entry else row.get(reset)
                    if type(deadline) in (int, float):
                        item[reset] = deadline
                        if deadline <= now:
                            item["stale"] = True
                            continue
                    if type(left) in (int, float) and 0 <= left <= 100:
                        item[key] = left
                plan = plan_type(entry.get("planType")) or plans.get(pid) or plan_type(row.get("plan"))
                if plan:
                    item["plan"] = _PLAN_LABELS[plan]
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

    def _login(self, tx, reg, raw, name, capture, target=None):
        alias = []
        identity = _identity(raw, alias)
        name = _name(name)
        row = next((r for r in reg["accounts"] if self._owner(r) == identity), None)
        if target is not None:
            _check(row and row["id"] == target, "login_failed")
        if row is None:
            row = self._new(reg)
            label = (alias[0] if alias else "Codex") + " " + row["id"][:6]
            row.update(accountID=identity[0], member=identity[1], displayName=label)
        if name:
            row["displayName"] = name
        if capture:
            # Saving the still-live old session must not undo a browser repair.
            _check(row.get("supersededLogin") != login_stamp(raw))
        row.pop("supersededLogin", None)
        if capture:
            state = tx.load(self.activation)
            if state:
                _check(self._matches(state, raw))
                if not state.get("api") and state["id"] is None:
                    # Re-capturing a forgotten live login reattaches the
                    # outstanding recovery record to its new local ID.
                    state.update(id=row["id"], owner=identity)
                    state.pop("forgottenOwner", None)
                    tx.set(self.activation, _json(state))
            if not state or not state.get("api"):
                reg["activeAccountID"] = row["id"]
                row["lastUsedAt"] = _date()
        else:
            # Browser sign-in saves a new session without activating it. Until
            # confirmation, neither quota reads nor switching away may copy the
            # old live login over it. A later, different Codex login wins again.
            active = tx.read(self.auth)
            if self._same_owner(active, identity) and login_stamp(active) != login_stamp(raw):
                row["supersededLogin"] = login_stamp(active)
        tx.set(self._secret(row), raw)
        return dict(self._finish(tx, reg), importedID=row["id"])

    def import_login(self, auth_bytes: bytes, name="", target=None):
        tx = _Changes()
        return self._login(tx, self._load(tx), auth_bytes, name, False, target)

    def _credential(self, tx, row):
        _check(not row.get("apiProvider"), "unsupported")
        raw = tx.read(self._secret(row))
        _check(_identity(raw) == self._owner(row))
        return raw

    def _live_login(self, row, active):
        return (self._same_owner(active, self._owner(row))
                and row.get("supersededLogin") != login_stamp(active))

    def profile_state(self, id):
        """Return the login to use and a guard against concurrent saved edits."""
        tx = _Changes()
        reg = self._load(tx)
        profile = self._find(reg, id)
        saved = self._credential(tx, profile)
        active = tx.read(self.auth)
        return (active if self._live_login(profile, active) else saved), saved

    def profile_auth(self, id):
        return self.profile_state(id)[0]

    def refresh_auth(self, id, previous: bytes, updated: bytes, previous_saved=None):
        tx = _Changes()
        row = self._find(self._load(tx), id)
        _check(_identity(updated) == self._owner(row) == _identity(previous))
        saved = self._credential(tx, row)
        _check(saved == previous or saved == previous_saved)
        active = tx.read(self.auth)
        if self._live_login(row, active):
            _check(active == previous)
            tx.set(self.auth, updated)
        else:
            _check(saved == previous)
        tx.set(self._secret(row), updated)
        tx.commit()

    @staticmethod
    def _same_owner(raw, identity):
        try:
            return identity is not None and _identity(raw) == identity
        except AccountError:
            return False

    def _matches(self, state, active):
        if (_digest(active) == state["liveHash"] or self._same_owner(active, state.get("owner"))
                or (not state.get("api") and _signed_out(active))):
            return True
        # The live login can rotate after its saved profile was forgotten.
        # Keep the owner check without retaining the account ID or tokens.
        if state.get("forgottenOwner"):
            try:
                return _digest(_json(_identity(active))) == state["forgottenOwner"]
            except AccountError:
                pass
        return False

    def _cache(self, tx, pid, quota=None, plan=None):
        usage = tx.load(self.usage, {"entries": []})
        saved_plans = tx.load(self.plans, [])
        if quota and not plan:
            plan = next((plan_type(x.get("planType")) for x in usage["entries"] if x.get("profileID") == pid), None)
            plan = plan or next((plan_type(x.get("value", {}).get("planType")) for x in saved_plans
                                 if x.get("profileID") == pid), None)
        usage["entries"] = [x for x in usage["entries"] if x.get("profileID") != pid]
        plans = [x for x in saved_plans if x.get("profileID") != pid]
        if quota:
            usage["entries"].append(dict(profileID=pid, usage=quota, fetchedAt=_date(), planType=plan))
        if plan:
            plans.append(dict(profileID=pid, value=dict(planType=plan)))
        tx.set(self.usage, _json(usage))
        tx.set(self.plans, _json(plans))

    @classmethod
    def quota_windows(cls, limits):
        if not isinstance(limits, dict):
            return {}
        limit_id = limits.get("limitId")
        if limit_id is not None and (not isinstance(limit_id, str) or limit_id.lower() not in ("", "codex")):
            return {}
        usage = {}
        longest_week = 0
        for name in ("primary", "secondary"):
            period = limits.get(name)
            if not isinstance(period, dict):
                continue
            used = period.get("usedPercent")
            duration = period.get("windowDurationMins") or period.get("durationMinutes")
            if (type(used) not in (float, int) or not 0 <= used <= 100
                    or type(duration) not in (float, int)):
                continue
            # Older versions can omit the deadline. Never accept an explicitly
            # invalid deadline or replace a good reading with a malformed one.
            epoch = period.get("resetsAt")
            if epoch is not None and (type(epoch) not in (int, float) or not 0 < epoch < 32503680000):
                continue
            # Keep the same 6–8 day tolerance as the native weekly normalizer.
            if 6 * 1440 <= duration <= 8 * 1440 and duration > longest_week:
                longest_week = duration
                duration = 10080
            elif duration != 300:
                continue
            _, _, amount, date = cls._periods[duration]
            if duration == 300 and amount in usage:
                continue
            usage[amount] = int(100 - used + 0.5)
            usage.pop(date, None)
            if epoch is not None:
                usage[date] = _date(epoch)
        return usage

    def update_quota(self, id, limits: dict):
        tx = _Changes()
        reg = self._load(tx)
        row = self._find(reg, id)
        _check(not row.get("apiProvider") and isinstance(limits, dict), "quota_unavailable")
        usage = self.quota_windows(limits)
        _check(usage, "quota_unavailable")
        self._cache(tx, id, usage, plan_type(limits.get("planType")))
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
            # A Codex edit may have inserted lines ahead of a now-orphaned
            # overlay. Do not stack a second provider on top of it.
            _check(not re.search(rb"(?m)^# Aster: ", config or b""))
            original = config
            initial_auth = auth

        # Keep token rotations from the live login, including while an API
        # configuration is active. Do not infer a login from an API credential.
        try:
            active_identity = _identity(auth)
        except AccountError:
            active_identity = None
        owner = next((r for r in reg["accounts"] if active_identity and self._owner(r) == active_identity), None)
        use_live = owner is not None and self._live_login(owner, auth)
        if self._same_owner(initial_auth, active_identity):
            initial_auth = self._credential(tx, owner) if owner and not use_live else auth
        signed_out = _signed_out(auth)
        if use_live:
            tx.set(self._secret(owner), auth)
        if not state and reg.get("activeAccountID") and not signed_out:
            _check(owner and owner["id"] == reg["activeAccountID"])
        if pid == "restore":
            _check(state, "missing")
            if state.get("preserveAuth"):
                # The original login was explicitly forgotten. Restore only
                # the configuration, leaving the current Codex login intact.
                initial_auth, target = auth, owner
            else:
                target = next((r for r in reg["accounts"] if self._same_owner(initial_auth, self._owner(r))), None)
                if target:
                    initial_auth = auth if target is owner and use_live else self._credential(tx, target)
            tx.set(self.auth, initial_auth)
            tx.set(self.config, original)
            reg["activeAccountID"] = target["id"] if target else None
            return dict(id=pid, label="Codex", kind="restore")

        target = self._find(reg, pid)
        # A subscription may need to be reselected after sign-out or after
        # restoring a non-OpenAI provider while retaining the same auth.json.
        if pid == reg.get("activeAccountID"):
            _check(not target.get("apiProvider") and
                   (signed_out or (target is owner and not use_live)
                    or not _matches_route(_parse((config or b"").decode("utf-8")), target)), "active")
        review = dict(id=pid, label=self._label(target), kind="account")
        key = None
        if target.get("apiProvider"):
            key = self._key(tx, target)
            review.update(kind="api", baseURL=target["apiBaseURL"], model=target.get("apiModel", ""))
            live = auth
        else:
            # A file login replaces auth.json. Never overwrite an unrecognized
            # credential, even before a profile has been selected in Aster.
            _check(signed_out or active_identity is not None)
            live = auth if target is owner and use_live else self._credential(tx, target)
        configured, patch = _settings(original, target, key)
        try:
            live_id = _identity(live)
        except AccountError:
            live_id = None
        activation = dict(id=pid, api=key is not None, config=_encode(original), auth=_encode(initial_auth),
                          owner=live_id, liveHash=_digest(live), applied=_digest(configured), patch=patch)
        if state and state.get("preserveAuth"):
            activation.update(auth=None, preserveAuth=True)
        if state and state.get("forgottenOwner") and live == auth:
            activation.update(owner=None, forgottenOwner=state["forgottenOwner"])
        tx.set(self.activation, _json(activation))
        tx.set(self.auth, live)
        tx.set(self.config, configured)
        target["lastUsedAt"] = _date()
        reg["activeAccountID"] = pid
        return review

    def _remove(self, tx, reg, row):
        """Stage the local deletion and any required restoration for review."""
        pid = row["id"]
        secret = self._secret(row)
        # CODEX_HOME can point into the profile store. Never unlink a live
        # credential or configuration through an alias, junction or hard link.
        for live in (self.auth, self.config):
            try:
                _check(secret.resolve() != live.resolve() and not secret.samefile(live))
            except FileNotFoundError:
                pass  # Missing credential files must not strand a profile.
            except (OSError, RuntimeError):
                raise AccountError("conflict") from None
        selected = reg.get("activeAccountID") == pid
        api = bool(row.get("apiProvider"))
        restore = selected and api
        state = tx.load(self.activation)
        if state is not None:
            _check(state["id"] == reg.get("activeAccountID"))
        if restore:
            # Never discard an applied API key or its recovery record without
            # first verifying that this is still the reviewed provider.
            _check(state and state.get("api") and state.get("patch")
                   and state["patch"].get("provider") == row["apiProvider"])
            config = tx.read(self.config)
            _check(config and state["patch"]["prefix"].startswith("# Aster: " + pid + "\n"))
            if _tomllib is not None or _digest(config) != state["applied"]:
                _check(_matches_route(_parse((config or b"").decode("utf-8")), row))
            self._switch(tx, reg, "restore")
            tx.set(self.activation, None)
        elif not api:
            # Removing a subscription is local only, even after sign-out.
            # Preserve unrelated recovery data without retaining the removed
            # login or letting a future Restore bring it back.
            if selected:
                _check(not state or not state.get("api"))
                tx.read(self.auth)
                tx.read(self.config)
                reg["activeAccountID"] = None
            if state:
                owner = self._owner(row)
                before = _json(state)
                if selected:
                    state["id"] = None
                if owner and state.get("owner") == owner:
                    state.update(owner=None, forgottenOwner=_digest(_json(owner)))
                if self._same_owner(_decode(state["auth"]), owner):
                    state.update(auth=None, preserveAuth=True)
                if selected and not state["auth"] and not state.get("patch"):
                    tx.set(self.activation, None)
                elif _json(state) != before:
                    tx.set(self.activation, _json(state))
        reg["accounts"].remove(row)
        # Even a missing or unusable credential can be forgotten. Never use a
        # path from the caller and never recursively delete unrelated files.
        tx.set(secret, None)
        return dict(id=pid, label=self._label(row), kind="api" if api else "account",
                    active=selected, restartDesktop=bool(restore and self.apply_with_restart))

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
                   "capture": ("name",), "rename": ("id", "name"), "details": ("id",),
                   "reviewRemove": ("id",), "remove": ("id", "confirmation"),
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
        elif action in ("reviewRemove", "remove"):
            approval, self.approval = self.approval, None
            row = self._find(reg, pid)
            if action == "reviewRemove":
                snapshot = self._snapshot(reg)
                review = self._remove(tx, reg, row)
                token = secrets.token_urlsafe(32)
                self.approval = (("remove", pid), token, time.monotonic() + 120,
                                 tx.fingerprint(), review["restartDesktop"])
                return dict(snapshot, review=dict(review, confirmation=token))
            _check(approval and approval[0] == ("remove", pid) and approval[1] == req.get("confirmation")
                   and time.monotonic() <= approval[2], "confirmation")
            review = self._remove(tx, reg, row)
            _check(approval[3] == tx.fingerprint() and approval[4] == review["restartDesktop"])
            # Like switch review, allow normal quota reads during confirmation.
            # The fresh cache is included in the same rollback as the deletion.
            self._cache(tx, pid)
            if review["restartDesktop"]:
                return self.apply_with_restart(lambda: self._finish(tx, reg))
        elif action == "review":
            self.approval = None
            snapshot = self._snapshot(reg)
            source = next((r for r in reg["accounts"] if r["id"] == reg.get("activeAccountID")), None)
            allow_sign_out = bool(pid != "restore" and source and not source.get("apiProvider")
                                  and self._same_owner(tx.read(self.auth), self._owner(source)))
            review = self._switch(tx, reg, pid)
            if self.apply_with_restart:
                review["restartDesktop"] = True
            token = secrets.token_urlsafe(32)
            self.approval = pid, token, time.monotonic() + 120, tx.fingerprint(), allow_sign_out
            return dict(snapshot, review=dict(review, confirmation=token))
        elif action == "switch":
            approval, self.approval = self.approval, None
            _check(approval and approval[0] == pid and approval[1] == req.get("confirmation")
                   and time.monotonic() <= approval[2], "confirmation")
            self._switch(tx, reg, pid)
            expected, allow_sign_out = approval[3:]
            if allow_sign_out and _signed_out(tx.read(self.auth)):
                # After sign-out the source is no longer a live owner, so the
                # switch won't touch its saved file. Still check every reviewed
                # file, including that copy, through the final atomic commit.
                for path in expected:
                    tx.read(path)
                expected[self.auth] = _digest(tx.read(self.auth))
            _check(expected == tx.fingerprint())
            # Verify the approval before asking the desktop to quit. The
            # transaction checks all files again after it exits.
            if self.apply_with_restart:
                return self.apply_with_restart(lambda: self._finish(tx, reg, restoring=pid == "restore"))
        return self._finish(tx, reg, restoring=pid == "restore")
