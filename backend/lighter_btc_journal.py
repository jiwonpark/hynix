"""Single-writer, size-bounded JSONL journal for the public BTC feed."""
from __future__ import annotations

import errno
import json
import os
import shutil
import stat
import tempfile
import time
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024
BACKUPS = 3
RESERVE_BYTES = 512 * 1024 * 1024


class BtcEventJournal:
    """Keep complete lines, with the latest archived generation in .1."""

    def __init__(self, path: Path):
        self.path = path
        self.stream = None
        self.size = 0
        self.rotations = 0
        self._check_at = 0.0
        self._check_after_bytes = 0

    def close(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.close()

    def _part(self, n):
        return self.path.with_name(f"{self.path.name}.{n}") if n else self.path

    def _check_space(self, needed):
        # Also check by volume so a feed burst can't burn through the reserve.
        now = time.monotonic()
        if now >= self._check_at or needed > self._check_after_bytes:
            free = shutil.disk_usage(self.path.parent).free
            if free < RESERVE_BYTES + needed:
                raise OSError(errno.ENOSPC, "BTC journal paused to protect server disk reserve")
            self._check_at = now + 5
            self._check_after_bytes = min(1024 * 1024, free - RESERVE_BYTES)
        self._check_after_bytes -= needed

    def _seal_legacy(self, stream, end):
        """Import the newest complete records of an oversized pre-rotation file once.

        Write each archive atomically, keeping the original until all copies are
        durable. Read backwards by segment, not by loading the whole tape.
        """
        self._check_space(BACKUPS * MAX_BYTES)
        for n in range(1, BACKUPS + 1):
            if not end:
                break
            start = max(0, end - MAX_BYTES)
            if start:
                # Skip just the partial line crossing this segment's boundary.
                start -= 1
                while start < end:
                    block = os.pread(stream.fileno(), min(65536, end - start), start)
                    if not block:
                        raise OSError("Short read of BTC journal")
                    newline = block.find(b"\n")
                    if newline >= 0:
                        start += newline + 1
                        break
                    start += len(block)
            if start >= end:
                raise ValueError("BTC journal contains an oversized record")
            stream.seek(start)
            remaining = end - start
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=self.path.name + ".",
                                             delete=False) as out:
                temp = Path(out.name)
                try:
                    while remaining:
                        data = stream.read(min(remaining, 1024 * 1024))
                        if not data:
                            raise OSError("Short read of BTC journal")
                        out.write(data)
                        remaining -= len(data)
                    out.flush()
                    os.fsync(out.fileno())
                    os.replace(temp, self._part(n))
                finally:
                    temp.unlink(missing_ok=True)
            end = start
        directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        stream.truncate(0)

    def _open(self):
        fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        stream = os.fdopen(fd, "a+b", buffering=0)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("Expected a private BTC journal file")
            # A crash or short write can leave one unterminated last record.
            end = info.st_size
            while end:
                start = max(0, end - 65536)
                block = os.pread(fd, end - start, start)
                if len(block) != end - start:
                    raise OSError("BTC journal changed during recovery")
                newline = block.rfind(b"\n")
                if newline >= 0:
                    end = start + newline + 1
                    break
                end = start
            if end != info.st_size:
                stream.truncate(end)
            if end > MAX_BYTES:
                self._seal_legacy(stream, end)
            self.size = stream.seek(0, os.SEEK_END)
            self.stream = stream
        except BaseException:
            stream.close()
            raise

    def write(self, item):
        line = (json.dumps(item, separators=(",", ":"), allow_nan=False) + "\n").encode()
        if len(line) > MAX_BYTES:
            raise ValueError("BTC journal event exceeds segment size")
        if self.stream is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._check_space(len(line))
        if self.stream is None:
            self._open()
        if self.size + len(line) > MAX_BYTES:
            self.close()
            for n in range(BACKUPS, 0, -1):
                source = self._part(n - 1)
                if source.exists():
                    source.replace(self._part(n))
            self.rotations += 1
            self._open()
        # A single unbuffered write. Reopening after a short write repairs the tail.
        if self.stream.write(line) != len(line):
            raise OSError("Short write of BTC journal")
        self.size += len(line)
