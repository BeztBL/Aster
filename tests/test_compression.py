import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import compat

STDLIB_ZSTD = compat._stdlib_zstd
PYTHON_ZSTANDARD = compat._zstandard
SKIP_FRAME = b"\x50\x2a\x4d\x18\x02\x00\x00\x00xx"
# 250 x's compressed with a checksum, without a declared content size.
COMPRESSED = bytes.fromhex("28b52ffd04004d00001078780100750a6001b4df6f6b")
BAD_CHECKSUM = COMPRESSED[:-1] + b"\0"


def frame(data):
    """A single raw block in a Zstandard frame, no compression dependency."""
    header = b"\x28\xb5\x2f\xfd\xa0" + len(data).to_bytes(4, "little")
    return header + (len(data) * 8 + 1).to_bytes(3, "little") + data


class CompressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "归档 with spaces.jsonl.zst"
        fallback = patch.multiple(compat, _stdlib_zstd=None, _zstandard=None)
        fallback.start()
        self.addCleanup(fallback.stop)

    def test_finder_path_search(self):
        with patch.object(sys, "platform", "darwin"), patch.dict(os.environ, PATH="/usr/bin"), \
                patch.object(compat.shutil, "which") as which:
            compat._executable("node")
            paths = which.call_args.kwargs["path"].split(os.pathsep)
            self.assertEqual(paths, ["/usr/bin", "/opt/homebrew/bin", "/usr/local/bin"])

    def test_frame_walk_rejects_truncation_including_second_frame(self):
        skip = SKIP_FRAME
        valid = frame(b"first\n")
        last = frame(b"last\n")
        self.path.write_bytes(valid + skip + last)
        self.assertEqual(compat._check_frames(self.path), [
            (0, len(valid) - 1),
            (len(valid + skip), len(valid + skip + last) - 1),
        ])
        for broken in (b"", b"not zstd", valid + skip[:-1], valid + last[:8], valid + last[:-1]):
            with self.subTest(broken=broken):
                self.path.write_bytes(broken)
                with self.assertRaises((EOFError, ValueError)):
                    compat._check_frames(self.path)

    def test_available_python_and_cli_backends(self):
        backends = []
        if STDLIB_ZSTD:
            backends.append(("stdlib", STDLIB_ZSTD, None))
        if PYTHON_ZSTANDARD:
            backends.append(("zstandard", None, PYTHON_ZSTANDARD))
        if compat._executable("zstd"):
            backends.append(("cli", None, None))
        if not backends:
            self.skipTest("No Python or CLI Zstandard backend")
        for name, stdlib, package in backends:
            with self.subTest(backend=name), patch.multiple(compat, _stdlib_zstd=stdlib, _zstandard=package):
                data = frame("你好\r\n".encode()) + SKIP_FRAME + frame(b"") + COMPRESSED
                self.path.write_bytes(data)
                with compat.open_zstd_text(self.path) as stream:
                    self.assertEqual(list(stream), ["你好\n", "x" * 250])
                # The entire read fails even if a valid frame came first.
                for broken in (data[:-1], data + b"garbage", data + BAD_CHECKSUM):
                    self.path.write_bytes(broken)
                    with self.assertRaises((ValueError, EOFError)):
                        with compat.open_zstd_text(self.path) as stream:
                            stream.read()

    def test_missing_backend(self):
        with patch.object(compat, "_executable", return_value=None), self.assertRaises(RuntimeError):
            with compat.open_zstd_text(self.path):
                self.fail("No decoder available")

    def test_cli_nonzero_exit_rejects_partial_stdout(self):
        self.path.write_bytes(frame(b"input"))
        popen = subprocess.Popen

        def failed_cli(args, **kwargs):
            return popen([sys.executable, "-c", "print('partial'); raise SystemExit(1)"], **kwargs)

        with patch.object(compat, "_executable", return_value="zstd"), \
                patch.object(subprocess, "Popen", side_effect=failed_cli):
            with self.assertRaises(ValueError):
                with compat.open_zstd_text(self.path) as stream:
                    self.assertEqual(stream.read(), "partial\n")

    def test_unsupported_node_is_only_launched_once_per_sync(self):
        self.path.write_bytes(frame(b"text"))
        popen = subprocess.Popen

        def unsupported_node(args, **kwargs):
            return popen([sys.executable, "-c", "raise SystemExit(2)"], **kwargs)

        with patch.object(compat, "_executable", side_effect=lambda name: "node" if name == "node" else None), \
                patch.object(subprocess, "Popen", side_effect=unsupported_node) as launch:
            for expected in (1, 2):
                with compat.zstd_session():
                    for _ in range(3):
                        with self.assertRaises(RuntimeError):
                            with compat.open_zstd_text(self.path):
                                self.fail("Unsupported decoder")
                    self.assertEqual(launch.call_count, expected)

    def test_node_reuse_errors_and_cleanup(self):
        node = compat._executable("node")
        if not node or subprocess.call([node, "-e", "process.exit(require('zlib').createZstdDecompress?0:1)"]):
            self.skipTest("Node with Zstandard support unavailable")
        children = []
        popen = subprocess.Popen

        def launch(*args, **kwargs):
            child = popen(*args, **kwargs)
            children.append(child)
            return child

        # Exercise a multibyte code point straddling a decoder chunk boundary.
        text = "a" * 65535 + "🦊\n"
        self.path.write_bytes(frame(text.encode()) + SKIP_FRAME + frame(b"next\n"))
        with patch.object(compat, "_executable", side_effect=lambda name: node if name == "node" else None), \
                patch.object(subprocess, "Popen", side_effect=launch), compat.zstd_session():
            for _ in range(3):
                with compat.open_zstd_text(self.path) as stream:
                    self.assertEqual(list(stream), [text, "next\n"])
            self.assertEqual(len(children), 1)
            # Never reuse a worker after a partial read.
            with compat.open_zstd_text(self.path) as stream:
                self.assertEqual(stream.read(1), "a")
            self.assertIsNotNone(children[0].poll())
            # Valid frame boundaries, corrupt content.
            self.path.write_bytes(frame(b"first") + BAD_CHECKSUM)
            with self.assertRaises((OSError, EOFError, ValueError)):
                with compat.open_zstd_text(self.path) as stream:
                    stream.read()
            self.path.write_bytes(COMPRESSED)
            with compat.open_zstd_text(self.path) as stream:
                self.assertEqual(stream.read(), "x" * 250)
        self.assertTrue(all(child.poll() is not None for child in children))


if __name__ == "__main__":
    unittest.main()
