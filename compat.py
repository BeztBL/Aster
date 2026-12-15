"""Cross-platform compatibility helpers for macOS, Linux, and Windows (Python 3.9+)."""

from contextlib import contextmanager
from contextvars import ContextVar
from types import SimpleNamespace
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

try:
    import fcntl as _fcntl
except ImportError:
    _fcntl = None

try:
    import msvcrt as _msvcrt
except ImportError:
    _msvcrt = None

try:
    from compression import zstd as _stdlib_zstd
except ImportError:
    _stdlib_zstd = None

try:
    import zstandard as _zstandard
except ImportError:
    _zstandard = None

try:
    import tomllib as _tomllib
except ImportError:
    try:
        import tomli as _tomllib
    except ImportError:
        _tomllib = None


def default_data_dir(environ=None, home=None, platform=None):
    """Return platform-native application data directory for AI Usage Hub."""
    env = os.environ if environ is None else environ
    if env.get("AI_USAGE_HUB_DATA_DIR"):
        return os.path.expanduser(env["AI_USAGE_HUB_DATA_DIR"])
    plat = sys.platform if platform is None else platform
    home_dir = str(home or env.get("USERPROFILE" if plat.startswith("win") else "HOME") or Path.home())
    if plat == "darwin":
        import posixpath
        return posixpath.join(home_dir, "Library", "Application Support", "AIUsageHub")
    if plat.startswith("win"):
        import ntpath
        local_app = env.get("LOCALAPPDATA") or ntpath.join(home_dir, "AppData", "Local")
        return ntpath.join(local_app, "AIUsageHub")
    import posixpath
    xdg_data = env.get("XDG_DATA_HOME") or posixpath.join(home_dir, ".local", "share")
    return posixpath.join(xdg_data, "AIUsageHub")


@contextmanager
def file_lock(path, wait=True):
    """Acquire an exclusive advisory lock across POSIX (fcntl) and Windows (msvcrt)."""
    lock_path = Path(path)
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    open_mode = "a+b" if _fcntl is not None else ("r+b" if lock_path.exists() else "w+b")
    with open(lock_path, open_mode) as stream:
        if _fcntl is not None:
            flags = _fcntl.LOCK_EX | (0 if wait else _fcntl.LOCK_NB)
            _fcntl.flock(stream.fileno(), flags)
            try:
                yield
            finally:
                try:
                    _fcntl.flock(stream.fileno(), _fcntl.LOCK_UN)
                except OSError:
                    pass
        elif _msvcrt is not None:
            fd = stream.fileno()
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            os.lseek(fd, 0, os.SEEK_SET)
            mode = _msvcrt.LK_LOCK if wait else _msvcrt.LK_NBLCK
            try:
                _msvcrt.locking(fd, mode, 1)
            except OSError as exc:
                raise BlockingIOError(str(exc)) from exc
            try:
                yield
            finally:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        else:
            yield


def atomic_write_text(path, content, mode=0o600):
    """Atomically write UTF-8 text to disk across POSIX and Windows."""
    target = Path(path)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staged = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False) as fh:
            staged = Path(fh.name)
            fh.write(content)
        try:
            os.chmod(staged, mode)
        except OSError:
            pass
        os.replace(staged, target)
    finally:
        if staged is not None and staged.exists():
            try:
                staged.unlink()
            except OSError:
                pass


def _executable(name):
    # Finder-launched apps generally lack the Homebrew and Node installer paths.
    path = os.environ.get("PATH", os.defpath)
    if sys.platform == "darwin":
        path = os.pathsep.join([path, "/opt/homebrew/bin", "/usr/local/bin"])
    return shutil.which(name, path=path)


def _check_frames(path):
    """Node and python-zstandard may signal clean EOF halfway through a block.

    Walk only the Zstandard frame and block headers (RFC 8878, section 3).
    The decoder still checks block contents and checksums.
    """
    frames = []
    with open(path, "rb") as src:
        size = os.fstat(src.fileno()).st_size
        while src.tell() < size:
            start = src.tell()
            magic = int.from_bytes(src.read(4), "little")
            if 0x184D2A50 <= magic <= 0x184D2A5F:  # skippable frame
                length = src.read(4)
                if len(length) != 4:
                    raise EOFError("Truncated Zstandard frame")
                src.seek(int.from_bytes(length, "little"), 1)
                continue
            descriptor = src.read(1)
            if magic != 0xFD2FB528 or not descriptor:
                raise ValueError("Invalid Zstandard frame")
            flags = descriptor[0]
            single = bool(flags & 32)
            # Optional window descriptor, dictionary ID, frame content size.
            dict_id_size = (0, 1, 2, 4)[flags & 3]
            content_size = (int(single), 2, 4, 8)[flags >> 6]
            src.seek(int(not single) + dict_id_size + content_size, 1)
            while True:
                header = src.read(3)
                if len(header) != 3:
                    raise EOFError("Truncated Zstandard block")
                block = int.from_bytes(header, "little")
                rle = ((block >> 1) & 3) == 1
                src.seek(1 if rle else block >> 3, 1)
                if block & 1:
                    break
            if flags & 4:
                src.seek(4, 1)
            frames.append((start, src.tell() - 1))
        if not size or src.tell() != size:
            raise EOFError("Truncated Zstandard file")
    return frames


# A ready byte confirms support, then each chunk has a 4-byte big-endian length.
# A zero length marks successful EOF. On error, a broken pipe fails the read.
_NODE_READER = r"""
const fs = require('fs'), z = require('zlib'), { Writable } = require('stream');
if (typeof z.createZstdDecompress !== 'function') process.exit(2);
const { pipeline } = require('stream/promises');
process.stdout.write('1');
const lines = require('readline').createInterface({ input: process.stdin });
(async () => {
  for await (const line of lines) {
    // Node can silently stop at the first of several concatenated frames.
    const [path, frames] = JSON.parse(line);
    for (const [start, end] of frames) {
      const input = fs.createReadStream(path, {start, end});
      await pipeline(input, z.createZstdDecompress({chunkSize: 65536}),
        new Writable({write(chunk, _, done) {
          const length = Buffer.alloc(4);
          length.writeUInt32BE(chunk.length);
          process.stdout.write(length);
          process.stdout.write(chunk, done);
        }}));
      if (input.bytesRead !== end - start + 1) process.exit(1);
    }
    process.stdout.write(Buffer.alloc(4));
  }
})().catch(() => process.exit(1));
"""


class _NodeStream(io.RawIOBase):
    def __init__(self, pipe):
        self.pipe = pipe
        self.remaining = 0
        self.done = False

    def readable(self):
        return True

    def readinto(self, buf):
        if self.done:
            return 0
        if not self.remaining:
            header = self.pipe.read(4)
            if len(header) != 4:
                raise EOFError("Zstandard decoder failed")
            self.remaining = int.from_bytes(header, "big")
            if not self.remaining:
                self.done = True
                return 0
        view = memoryview(buf)[:self.remaining]
        count = self.pipe.readinto(view)
        if count != len(view):
            raise EOFError("Zstandard decoder stopped mid-block")
        self.remaining -= count
        return count


_node_session = ContextVar("zstd_node_session", default=None)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@contextmanager
def zstd_session():
    """Reuse the optional Node decoder during one sync, never between syncs."""
    session = SimpleNamespace(idle=[], unavailable=False)
    token = _node_session.set(session)
    try:
        yield
    finally:
        _node_session.reset(token)
        for proc in session.idle:
            with proc:
                proc.stdin.close()


@contextmanager
def _node_text(node, path):
    session = _node_session.get()
    if session and session.unavailable:
        raise RuntimeError("Node Zstandard support unavailable")
    frames = _check_frames(path)
    if session and session.idle:
        proc = session.idle.pop()
    else:
        proc = subprocess.Popen(
            [node, "-e", _NODE_READER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
        )
        # Avoid launching an unsupported Node version once per archive.
        if proc.stdout.read(1) != b"1":
            with proc:
                proc.kill()
            if session:
                session.unavailable = True
            raise RuntimeError("Node Zstandard support unavailable")
    raw = _NodeStream(proc.stdout)
    try:
        proc.stdin.write((json.dumps([os.fsdecode(path), frames]) + "\n").encode("ascii"))
        proc.stdin.flush()
        with io.TextIOWrapper(io.BufferedReader(raw, 65536), encoding="utf-8", errors="replace") as stream:
            yield stream
    finally:
        if session and raw.done:
            session.idle.append(proc)
        else:
            with proc:
                if not raw.done:
                    proc.kill()


@contextmanager
def open_zstd_text(path):
    """Stream UTF-8 from a local Zstandard file with checked decoder errors."""
    if _stdlib_zstd is not None:
        try:
            with _stdlib_zstd.open(path, "rt", encoding="utf-8", errors="replace") as stream:
                yield stream
        except _stdlib_zstd.ZstdError as exc:
            raise ValueError("Invalid Zstandard data") from exc
        return
    if _zstandard is not None:
        _check_frames(path)
        try:
            with open(path, "rb") as src:
                with _zstandard.ZstdDecompressor().stream_reader(src, read_across_frames=True) as reader:
                    with io.TextIOWrapper(reader, encoding="utf-8", errors="replace") as stream:
                        yield stream
        except _zstandard.ZstdError as exc:
            raise ValueError("Invalid Zstandard data") from exc
        return
    zstd = _executable("zstd")
    if zstd:
        # Open in Python so the CLI does not need to handle Unicode paths on Windows.
        with open(path, "rb") as src, subprocess.Popen(
            [zstd, "-d", "-c"], stdin=src, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
        ) as proc:
            with io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace") as stream:
                yield stream
                # A caller may close early after reading the metadata. Check the
                # decoder exit only at EOF, before closing the pipe ourselves.
                if not stream.closed and not stream.read(1) and proc.wait():
                    raise ValueError("Zstandard decoder failed")
        return
    node = _executable("node")
    if node:
        with _node_text(node, path) as stream:
            yield stream
        return
    raise RuntimeError("Cannot decompress .zst: install Python 3.14+, zstandard, zstd CLI or Node with zstd.")


def loads_toml(text):
    """Parse basic TOML configuration on Python 3.9+ without third-party dependencies."""
    if _tomllib is not None:
        return _tomllib.loads(text)
    root = {}
    current = root
    for raw_line in text.splitlines():
        line = re.sub(r"\s+#.*$", "", raw_line).strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line.strip("[]").strip()
            current = root
            for part in [p.strip().strip('"').strip("'") for p in sec.split(".") if p.strip()]:
                current = current.setdefault(part, {})
            continue
        if "=" in line:
            k, _, v = line.partition("=")
            key = k.strip().strip('"').strip("'")
            val = v.strip()
            if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                current[key] = val[1:-1]
            elif val.lower() in ("true", "false"):
                current[key] = val.lower() == "true"
            elif re.fullmatch(r"-?\d+", val):
                current[key] = int(val)
            else:
                current[key] = val
    return root


def mask_email(email):
    """Redact email address for UI display (e.g. 'b***@gmail.com')."""
    if not isinstance(email, str) or "@" not in email:
        return ""
    local, _, domain = email.strip().partition("@")
    if not local or not domain:
        return ""
    prefix = local[0] if len(local) <= 2 else local[:2]
    return f"{prefix}***@{domain}"
