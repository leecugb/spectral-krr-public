#!/usr/bin/env python3
"""Small recoverable transaction helper for related local UTF-8 data files."""
import hashlib
import json
import os
import shutil
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

PREFIX = ".verdict-transaction-"
BACKUP_PREFIX = ".verdict-backup-"


def _write_sync(path, content):
    with path.open("wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def recover_transactions(root):
    """Roll back any interrupted transaction, making a retry safe."""
    root = Path(root)
    recovered = []
    for manifest in sorted(root.glob(PREFIX + "*.json")):
        try:
            state = json.loads(manifest.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError(
                f"unreadable transaction manifest preserved for manual recovery: {manifest}"
            ) from error
        directory = Path(state["directory"])
        if directory.parent != root or not directory.name.startswith(BACKUP_PREFIX):
            raise ValueError(f"invalid transaction directory in {manifest}")
        for item in state["targets"]:
            target, backup = Path(item["path"]), Path(item["backup"])
            if not target.is_absolute() or not target.is_relative_to(root) or backup.parent != directory:
                raise ValueError(f"invalid transaction target or backup in {manifest}")
            if backup.exists():
                os.replace(backup, target)
            elif not item.get("existed", True) and target.exists():
                target.unlink()
        manifest.unlink()
        shutil.rmtree(directory, ignore_errors=True)
        recovered.append(str(manifest))
    for directory in root.glob(BACKUP_PREFIX + "*"):
        if directory.is_dir():
            # No manifest means either staging never touched a target, or the
            # committed transaction was already unlinked. Both are safe to clean.
            shutil.rmtree(directory, ignore_errors=True)
    return recovered


def atomic_write_many(writes):
    """Write related text files with backups, rollback, and crash recovery.

    A manifest is durable before the first replacement. Any interruption before
    commit is rolled back by the next recover_transactions(root) call. Once the
    manifest is removed, the complete new set is committed.
    """
    if not writes:
        return
    serialized = {Path(path): content.encode("utf-8") for path, content in writes.items()}
    root = Path(os.path.commonpath([str(path.parent) for path in serialized]))
    recover_transactions(root)
    token = uuid.uuid4().hex
    directory = root / (BACKUP_PREFIX + token)
    manifest = root / (PREFIX + token + ".json")
    directory.mkdir()
    targets = []
    try:
        for index, (path, content) in enumerate(serialized.items()):
            new_path = directory / f"{index}.new"
            backup_path = directory / f"{index}.before"
            existed = path.exists()
            _write_sync(new_path, content)
            if existed:
                _write_sync(backup_path, path.read_bytes())
            targets.append({"path": str(path), "backup": str(backup_path), "new": str(new_path), "existed": existed, "sha256": hashlib.sha256(content).hexdigest()})
        _write_sync(manifest, json.dumps({"format": 1, "directory": str(directory), "targets": targets}, ensure_ascii=False, indent=1).encode("utf-8"))
        for item in targets:
            os.replace(item["new"], item["path"])
        for item in targets:
            if hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest() != item["sha256"]:
                raise OSError(f"post-write hash mismatch: {item['path']}")
    except Exception:
        try:
            for item in targets:
                backup = Path(item["backup"])
                if backup.exists():
                    os.replace(backup, item["path"])
                elif not item.get("existed", True) and Path(item["path"]).exists():
                    Path(item["path"]).unlink()
            if manifest.exists():
                manifest.unlink()
            shutil.rmtree(directory, ignore_errors=True)
        except Exception as rollback_error:
            raise RuntimeError(f"write failed and rollback is incomplete; rerun to recover {manifest}: {rollback_error}") from rollback_error
        raise
    manifest.unlink()
    shutil.rmtree(directory, ignore_errors=True)


@contextmanager
def writer_lock(root, timeout=120):
    """Serialize read/validate/write sequences; OS releases the lock on exit."""
    root = Path(root)
    path = root / ".verdict-writer.lock"
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        deadline = time.monotonic() + timeout
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if time.monotonic() >= deadline:
                        raise ValueError(f"another verdict writer holds the root lock: {root}") from error
                    time.sleep(0.05)
        else:
            import fcntl
            while True:
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as error:
                    if time.monotonic() >= deadline:
                        raise ValueError(f"another verdict writer holds the root lock: {root}") from error
                    time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
