"""Private, same-host queue. No network listener, arbitrary report names or overwrite."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

from .protocol import MAX_BYTES, BridgeError, check_task_id, loads, valid_id

REPORTS = (
    "summary.json", "scenario.json", "environment.json", "world-diff.json", "report.md", "repro.json",
)
REPORT_MAX = 64 * 1024 * 1024
EVENT_MAX = 8 * 1024 * 1024
CAPTURE_MAX = 40 * 1024 * 1024


def _guard(path: Path, *, directory: bool, missing: bool) -> bool:
    """Reject symlinks, Windows junctions, special files and directory/file confusion."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing:
            return False
        raise BridgeError("NOT_FOUND", "bridge directory or file is missing") from None
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if not check(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise BridgeError("UNSAFE_PATH", "expected a regular file or directory in the private queue")
    return True


def _new_file(path: Path, payload: bytes) -> bool:
    """Publish a complete file exclusively. A competing writer can only see the full payload."""
    handle, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp", prefix=".mtb-")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            if os.name == "nt":
                # On Windows rename fails when dst exists. On POSIX it would replace dst.
                os.rename(name, path)
            else:
                os.link(name, path)
        except FileExistsError:
            # A ready marker may already have been acknowledged by the game.
            _guard(path, directory=False, missing=True)
            return False
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return True
    finally:
        Path(name).unlink(missing_ok=True)


class Store:
    def __init__(self, root: os.PathLike | str):
        self.root = Path(root).absolute()
        _guard(self.root, directory=True, missing=False)

    def _file(self, *parts: str, create=False) -> Path:
        # All parts are fixed literals except checked task IDs and allowlisted report names.
        path = self.root
        _guard(path, directory=True, missing=False)
        for part in parts[:-1]:
            path /= part
            if create:
                path.mkdir(exist_ok=True, mode=0o700)
            _guard(path, directory=True, missing=not create)
        return path / parts[-1]

    def _read(self, *parts: str, size=REPORT_MAX) -> bytes | None:
        path = self._file(*parts)
        if not _guard(path, directory=False, missing=True):
            return None
        try:
            with path.open("rb") as stream:
                raw = stream.read(size + 1)
        except FileNotFoundError:
            return None
        if len(raw) > size:
            raise BridgeError("TOO_LARGE", "file exceeds the SDK read limit")
        return raw

    def status(self) -> dict:
        raw = self._read("status.json", size=MAX_BYTES)
        if raw is None:
            raise BridgeError("OFFLINE", "no game handshake in MTB_ROOT")
        return loads(raw)

    def request(self, task_id: str) -> bytes | None:
        return self._read("requests", check_task_id(task_id) + ".json", size=MAX_BYTES)

    def recording(self, task_id: str) -> bytes | None:
        return self._read("runs", check_task_id(task_id), "scenario.json", size=MAX_BYTES)

    def reproduction(self, task_id: str) -> bytes | None:
        return self._read("runs", check_task_id(task_id), "repro.json", size=MAX_BYTES)

    def screenshot(self, task_id: str, step_id: str, expected_bytes: int) -> bytes:
        # Never construct a path from client-reported image.path.
        if not valid_id(step_id):
            raise BridgeError("INVALID_STEP_ID", "invalid capture step id")
        path = self._file("runs", check_task_id(task_id), "visual", step_id + ".png")
        _guard(path, directory=False, missing=False)
        before = path.lstat()
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not os.path.samestat(before, info) or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
                raise BridgeError("UNSAFE_PATH", "expected an isolated capture file")
            if info.st_size != expected_bytes or not 0 < info.st_size <= CAPTURE_MAX:
                raise BridgeError("INVALID_CAPTURE", "unexpected screenshot size")
            data = stream.read(info.st_size + 1)
        if len(data) != expected_bytes:
            raise BridgeError("INVALID_CAPTURE", "capture changed during read")
        return data

    def publish(self, task_id: str, body: bytes) -> bool:
        path = self._file("requests", check_task_id(task_id) + ".json", create=True)
        return _new_file(path, body)

    def marker(self, task_id: str, *, cancel=False) -> bool:
        directory, suffix = ("cancel", ".cancel") if cancel else ("inbox", ".ready")
        path = self._file(directory, check_task_id(task_id) + suffix, create=True)
        return _new_file(path, b"")

    def started(self, task_id: str) -> bool:
        path = self._file("runs", check_task_id(task_id))
        return _guard(path, directory=True, missing=True)

    def report(self, task_id: str, name: str, *, optional=False):
        if name not in REPORTS and name != "progress.json":
            raise BridgeError("INVALID_REPORT", "unsupported report name")
        raw = self._read("runs", check_task_id(task_id), name)
        if raw is None:
            if optional:
                return None
            raise BridgeError("NOT_FOUND", "report is not available", taskId=task_id, name=name)
        if name == "report.md":
            try:
                return raw.decode("utf-8")
            except UnicodeError as exc:
                raise BridgeError("INVALID_REPORT", "expected UTF-8 Markdown") from exc
        record = loads(raw)
        if not isinstance(record, dict):
            raise BridgeError("INVALID_REPORT", "expected a JSON object")
        if name in ("progress.json", "summary.json") and record.get("taskId", task_id) != task_id:
            raise BridgeError("INVALID_REPORT", "report refers to another task")
        return record

    def journal(self, task_id: str, *, terminal: bool):
        path = self._file("runs", check_task_id(task_id), "events.jsonl")
        if not _guard(path, directory=False, missing=True):
            return
        with path.open("rb") as stream:
            previous = 0
            while raw := stream.readline(EVENT_MAX + 1):
                if len(raw) > EVENT_MAX:
                    raise BridgeError("TOO_LARGE", "event exceeds the SDK read limit")
                # A writer can be between appending a JSON value and its trailing newline.
                if not raw.endswith(b"\n") and not terminal:
                    break
                record = loads(raw)
                if (not isinstance(record, dict) or type(record.get("seq")) is not int
                        or record["seq"] <= previous):
                    raise BridgeError("INVALID_REPORT", "event sequence must increase")
                previous = record["seq"]
                yield record, len(raw)

    def events(self, task_id: str, cursor: int, limit: int, *, terminal: bool) -> tuple[list, int, bool]:
        page = []
        total = 0
        for record, length in self.journal(task_id, terminal=terminal):
            if record["seq"] <= cursor:
                continue
            if len(page) == limit or (page and total + length > EVENT_MAX):
                return page, cursor, True
            page.append(record)
            total += length
            cursor = record["seq"]
        return page, cursor, False
