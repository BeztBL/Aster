"""Check Aster's public GitHub release feed. Never fetch or run release assets."""
import json
import os
from pathlib import Path
import re
import sys
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from compat import atomic_write_text, default_data_dir, file_lock


CURRENT_VERSION = "2.2.0"
FEED = "https://api.github.com/repos/BeztBL/Aster/releases/latest"
TAG_URL = "https://github.com/BeztBL/Aster/releases/tag/v"
INTERVAL = 6 * 3600
RETRY = 30 * 60
MAX_BYTES = 512 * 1024
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _notes(body):
    """Plain-text changelog. Aster's release preamble usually contains a download table."""
    body = body[:16384].replace("\r\n", "\n")
    heading = re.search(r"^#{1,6} +(?:更新内容|更新日志|What changed|What's new)", body, re.M | re.I)
    if heading:
        body = body[heading.start():]
    body = re.sub(r"^#{1,6} +", "", body, flags=re.M)
    body = re.sub(r"!?\[([^\[\]\n]*)\]\([^()\n]*\)", r"\1", body)
    body = re.sub(r"[\x00-\x09\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", " ", body)
    body = body.replace("**", "").replace("`", "").strip()
    return body[:7999] + "…" if len(body) > 8000 else body


def _fetch():
    request = Request(FEED, headers={"Accept": "application/vnd.github+json", "User-Agent": "Aster"})
    try:
        with build_opener(_NoRedirect).open(request, timeout=5) as response:
            if response.status != 200 or response.geturl() != FEED:
                raise ValueError("Unexpected release response")
            raw = response.read(MAX_BYTES + 1)
    except HTTPError as exc:
        exc.close()
        raise
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversize release response")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise ValueError("Not a stable release")
    tag = data.get("tag_name")
    body = data.get("body")
    if (not isinstance(tag, str) or not tag.startswith("v") or not VERSION.fullmatch(tag[1:])
            or data.get("html_url") != TAG_URL + tag[1:]
            or (body is not None and not isinstance(body, str))):
        raise ValueError("Invalid Aster release")
    return tag[1:], _notes(body or "")


def _load(path):
    try:
        with path.open("rb") as stream:
            data = json.loads(stream.read(65536))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _newer(version):
    return tuple(map(int, version.split("."))) > tuple(map(int, CURRENT_VERSION.split(".")))


def run(action="poll"):
    """Return a display snapshot. Explicit checks are independent of the automatic preference."""
    if action not in ("poll", "check", "enable", "disable", "dismiss"):
        raise ValueError("Unknown update action")
    path = Path(default_data_dir()) / ".release-updates.json"
    with file_lock(path.with_suffix(".lock")):
        now = int(time.time())
        saved = _load(path)
        enabled = saved.get("enabled") is not False
        version = saved.get("version")
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            version = ""
        notes = saved.get("notes")
        notes = _notes(notes) if version and isinstance(notes, str) else ""
        dismissed = saved.get("dismissed") == version and bool(version)
        checked = saved.get("checkedAt")
        if type(checked) is not int or not 0 <= checked <= now:
            checked = 0
        retry = saved.get("retryAt")
        if type(retry) is not int or not now < retry <= now + RETRY:
            retry = 0

        if action in ("enable", "disable"):
            enabled = action == "enable"
        if action == "dismiss" and version and _newer(version):
            dismissed = True
        manual = action == "check"
        offline = os.environ.get("AI_USAGE_HUB_OFFLINE") == "1"
        due = not retry and (not checked or now - checked >= INTERVAL)
        if not offline and (manual or (enabled and due and action in ("poll", "enable"))):
            try:
                latest, notes = _fetch()
            except (OSError, HTTPException, ValueError, RecursionError):
                retry = now + RETRY
            else:
                dismissed = dismissed and version == latest and not manual
                version, checked, retry = latest, now, 0

        cache = dict(enabled=enabled, version=version, notes=notes, checkedAt=checked,
                     retryAt=retry, dismissed=version if dismissed else "")
        if cache != saved:
            atomic_write_text(path, json.dumps(cache, ensure_ascii=False))
        available = bool(version) and _newer(version)
        error = "offline" if offline else "unavailable" if retry else ""
        return dict(current=CURRENT_VERSION, enabled=enabled, available=available,
                    version=version, notes=notes, dismissed=dismissed and available,
                    checkedAt=checked, error=error)


if __name__ == "__main__":
    print(json.dumps(run(*sys.argv[1:]), ensure_ascii=True))
