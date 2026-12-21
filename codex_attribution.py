"""Local Codex attribution. Keep parsing independent of mutable Switcher state."""
from bisect import bisect_right
from collections import defaultdict
import hashlib
import json
import math
import os
import re

from compat import atomic_write_text, file_lock
from discovery import safe_provider

# The four Switcher presets write the same model_provider into Codex.
_MIAO_PRESETS = {"miaoapi", "miaoapi-global", "miaoapi-cn-2", "miaoapi-global-2"}
WINDOWS = {300: ("codexFiveHourReset", "fiveHourResetsAt"),
           10080: ("codexWeekReset", "weeklyResetsAt")}
SLOP = 2  # cache ISO dates and rollout reset epochs have different precision
# Before our first refresh lastUsedAt is only a single point per profile.
# Never extrapolate those sparse historical points across long inactive gaps.
BOOTSTRAP_SECONDS = 3600


def provider_id(value):
    if isinstance(value, str) and value.strip().lower() in _MIAO_PRESETS:
        return "miaoapi"
    return safe_provider(value)


def codex_account_id(value):
    value = value.strip().lower() if isinstance(value, str) else ""
    if re.fullmatch(r"(?:[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|acct[-_][a-z0-9_-]{1,64})", value):
        return value
    return ""


def _digest(value):
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:16]


def public_account_key(key):
    """Profile keys are already opaque. Hash subscription IDs before export."""
    return "acct:" + _digest(key) if key.startswith("acct:") else key


def api_profile_key(provider, pid):
    return "api:" + provider + ":" + _digest("profile:" + pid)


def _seconds(value):
    return type(value) in (float, int) and 0 < value < 253402300800 and math.isfinite(value)


def reset_fields(limits):
    """Only keep reset instants for known durations. Primary/secondary can swap."""
    if not isinstance(limits, dict):
        return {}
    fields = {}
    for name in ("primary", "secondary"):
        window = limits.get(name)
        if not isinstance(window, dict):
            continue
        minutes, reset = window.get("window_minutes"), window.get("resets_at")
        if type(minutes) is int and minutes in WINDOWS and _seconds(reset):
            fields[WINDOWS[minutes][0]] = reset
    return fields


def default_source(path, home):
    if not path:
        return False
    root = os.path.normcase(os.path.abspath(os.path.join(home, ".codex")))
    return os.path.normcase(os.path.abspath(path)).startswith(root + os.sep)


def _opaque(key):
    return isinstance(key, str) and re.fullmatch(r"(?:acct|api:[a-z0-9_-]+):[0-9a-f]{16}", key)


def _merge_history(directory, switches, resets, now):
    """Merge observations under lock. A removed profile still ends the preceding interval."""
    path = os.path.join(directory, "codex_attribution.json")
    try:
        with file_lock(os.path.join(directory, ".codex-attribution.lock")):
            try:
                with open(path, encoding="utf-8") as stream:
                    saved = json.load(stream)
            except FileNotFoundError:
                saved = {}
            if not isinstance(saved, dict) or saved.get("version", 1) != 1:
                return
            # Concurrent exports can acquire this lock out of snapshot order.
            newer = False
            for row in saved.get("switches", []):
                if not isinstance(row, list) or len(row) != 3:
                    continue
                at, key, through = row
                if _seconds(at) and _opaque(key) and _seconds(through) and at <= through:
                    newer |= through > now
                    if at <= now:
                        switches[at, key] = max(min(now, through), switches.get((at, key), at))
            for row in saved.get("resets", []):
                if not isinstance(row, list) or len(row) != 3:
                    continue
                minutes, reset, key = row
                if (type(minutes) is int and minutes in WINDOWS and _seconds(reset)
                        and _opaque(key) and key.startswith("acct:")):
                    if reset <= now + minutes * 60 + SLOP:
                        resets.add((minutes, reset, key))
                    else:
                        newer = True
            if newer:
                return
            merged = {"version": 1, "switches": [[at, key, end] for (at, key), end in sorted(switches.items())],
                      "resets": [list(row) for row in sorted(resets)]}
            if saved != merged:
                atomic_write_text(path, json.dumps(merged, separators=(",", ":")))
    except (OSError, ValueError, TypeError, RecursionError):
        # A damaged or read-only history must never prevent a usage refresh.
        pass


class Attribution:
    def __init__(self, metadata, now, home, directory=None):
        self.home = home
        self.profiles = defaultdict(list)
        self.dedicated = set()
        self.subscriptions = set()
        self.keys = {public_account_key(key): key for key in metadata}
        self.timeline = defaultdict(set)
        self.windows = defaultdict(set)
        self.active = set()
        switches, resets = {}, set()
        for key, meta in metadata.items():
            public = public_account_key(key)
            if meta.get("kind") == "api":
                self.profiles[meta["apiProvider"]].append(key)
                if meta.get("_dedicatedProvider"):
                    self.dedicated.add(meta["apiProvider"])
            elif meta.get("kind") == "account":
                self.subscriptions.add(key)
                for minutes, reset in meta.get("_resets", {}).items():
                    if _seconds(reset) and reset <= now + minutes * 60 + SLOP:
                        resets.add((minutes, reset, public))
            else:
                continue
            created = meta.get("_created")
            at = meta.get("_used")
            if _seconds(at) and (not _seconds(created) or created <= at) and at <= now:
                if meta.get("isActive"):
                    self.active.add((at, public))
                switches[at, public] = now if meta.get("isActive") else at
        if directory and (switches or resets or os.path.isfile(os.path.join(directory, "codex_attribution.json"))):
            _merge_history(directory, switches, resets, now)
        self.switches = switches
        for at, public in switches:
            self.timeline[at].add(public)
        self.times = sorted(self.timeline)
        for minutes, reset, public in resets:
            self.windows[minutes, int(reset)].add((reset, public))

    def _switch(self, when):
        index = bisect_right(self.times, when) - 1
        if index < 0:
            return None
        at = self.times[index]
        candidates = self.timeline[at]
        if len(candidates) != 1:
            return "unknown"
        public = next(iter(candidates))
        through = self.switches[at, public]
        if when > through:
            if not self.active or index + 1 == len(self.times) or when > through + BOOTSTRAP_SECONDS:
                return None
        return self.keys.get(public, "unknown")

    def _quota(self, step, when):
        candidates = set()
        for minutes, (field, _) in WINDOWS.items():
            reset = step.get(field)
            if not _seconds(reset) or not when - SLOP <= reset <= when + minutes * 60 + SLOP:
                continue
            for second in range(int(reset) - SLOP, int(reset) + SLOP + 1):
                for actual, public in self.windows.get((minutes, second), ()):
                    if abs(actual - reset) <= SLOP and when - SLOP <= actual <= when + minutes * 60 + SLOP:
                        candidates.add(public)
        if len(candidates) > 1:
            return "unknown"
        if candidates:
            return self.keys.get(next(iter(candidates)), "unknown")
        return None

    def resolve(self, entry, step):
        if entry.get("codexProfile"):
            return "profile", "profile"
        provider = provider_id(step.get("codexProvider", entry.get("codexProvider")))
        when = step.get("t")
        timed = _seconds(when) and not step.get("timeEstimated") and step.get("k") != "sqlite"
        local = step.get("codexLocal")
        if local is None:
            local = default_source(entry.get("sourcePath"), self.home)
        switched = self._switch(when) if timed and local else None
        explicit = codex_account_id(step.get("codexEventAccountId"))
        if explicit:
            return "acct:" + explicit, "event"
        if timed:
            quota = self._quota(step, when)
            if quota:
                return (quota, "quota") if quota != "unknown" else ("unknown", "unresolved")
        profiles = self.profiles.get(provider, ())
        # A per-profile provider identifies older and untimed events without
        # extrapolating a switch timestamp. Shared presets still need evidence.
        if provider in self.dedicated and len(profiles) == 1:
            return profiles[0], "provider"
        if switched in profiles:
            return switched, "switch"
        if provider and provider != "openai":
            key = "api:" + provider
            return key, "unresolved" if profiles else "provider"
        if switched and switched.startswith("api:"):
            return "unknown", "unresolved"
        if switched in self.subscriptions:
            return switched, "switch"
        if switched == "unknown" or (len(self.subscriptions) > 1 and any(
                field in step for field, _ in WINDOWS.values())):
            return "unknown", "unresolved"
        creator = codex_account_id(step.get("codexAccountId", entry.get("codexAccountId")))
        if creator:
            return "acct:" + creator, "session"
        return "unknown", "unresolved"
