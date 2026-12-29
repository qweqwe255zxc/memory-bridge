from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from .config import Settings
from .vault import VaultError


def _member(relative: str) -> str:
    # A backslash is literal on POSIX, but some ZIP readers treat it as a separator.
    # A separate namespace keeps ordinary names such as "a%5Cb" unambiguous.
    if "\\" in relative:
        return "posix/" + relative.replace("%", "%25").replace("\\", "%5C")
    return "vault/" + relative


def _contents(archive: zipfile.ZipFile) -> tuple[dict, dict[str, str]]:
    """Use exactly the same inventory and path checks for doctor and restore."""
    members = archive.infolist()
    if len(members) > 100_000 or sum(m.file_size for m in members) > 10_000_000_000:
        raise VaultError("Backup exceeds size limits")
    names = {m.filename for m in members}
    if len(names) != len(members):
        raise VaultError("Backup contains duplicate members")
    if "manifest.json" not in names:
        raise VaultError("Backup manifest is missing")
    manifest = json.loads(archive.read("manifest.json"))
    if (
        not isinstance(manifest, dict)
        or manifest.get("version") not in (1, 2)
        or not isinstance(manifest.get("files"), dict)
    ):
        raise VaultError("Invalid backup manifest")
    files = manifest["files"]
    if names != files.keys() | {"manifest.json"}:
        raise VaultError("Backup members do not match manifest")
    targets = {}
    for name in files:
        info = archive.getinfo(name)
        if stat.S_ISLNK(info.external_attr >> 16) or info.is_dir():
            raise VaultError("Backup contains links or unexpected directories")
        path = PurePosixPath(name)
        if path.as_posix() != name or ".." in path.parts or "\\" in name:
            raise VaultError("Invalid backup member path")
        if name == "state.sqlite3" or name.startswith("vault/"):
            targets[name] = name
        elif manifest["version"] == 2 and name.startswith("posix/") and os.name == "posix":
            relative = name.removeprefix("posix/").replace("%5C", "\\").replace("%25", "%")
            if _member(relative) != name:
                raise VaultError("Invalid encoded backup member path")
            targets[name] = "vault/" + relative
        else:
            raise VaultError("Invalid backup member path")
    return manifest, targets


def _checked_read(archive: zipfile.ZipFile, name: str, digest: str) -> bytes:
    raw = archive.read(name)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise VaultError("Backup checksum mismatch")
    return raw


class Backups:
    def __init__(self, settings: Settings):
        self.settings = settings
        assert settings.data_dir is not None
        self.directory = settings.data_dir / "backups"

    def create(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination = self.directory / (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex + ".zip"
        )
        descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=".backup-")
        os.close(descriptor)
        manifest = {}
        try:
            with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:

                def fail(error: OSError) -> None:
                    raise VaultError("Cannot scan vault for backup") from error

                for base, directories, files, directory_fd in os.fwalk(
                    self.settings.vault, follow_symlinks=False, onerror=fail
                ):
                    directories[:] = sorted(d for d in directories if d != ".git")
                    for name in sorted(files):
                        mode = os.stat(name, dir_fd=directory_fd, follow_symlinks=False).st_mode
                        if stat.S_ISLNK(mode):
                            continue
                        if not stat.S_ISREG(mode):
                            raise VaultError("Backup refuses non-regular files")
                        fd = os.open(
                            name,
                            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                            dir_fd=directory_fd,
                        )
                        with os.fdopen(fd, "rb") as stream:
                            before = os.fstat(stream.fileno())
                            if not stat.S_ISREG(before.st_mode):
                                raise VaultError("File changed to a non-regular file during backup")
                            raw = stream.read()
                            after = os.fstat(stream.fileno())
                        if (before.st_mtime_ns, before.st_size) != (
                            after.st_mtime_ns,
                            after.st_size,
                        ):
                            raise VaultError("File changed during backup; retry")
                        relative = (Path(base) / name).relative_to(self.settings.vault).as_posix()
                        member = _member(relative)
                        archive.writestr(member, raw)
                        manifest[member] = hashlib.sha256(raw).hexdigest()
                state = self.settings.data_dir / "state.sqlite3"
                if state.exists():
                    with tempfile.TemporaryDirectory() as folder:
                        snapshot = Path(folder) / "state.sqlite3"
                        source = sqlite3.connect(state)
                        target = sqlite3.connect(snapshot)
                        try:
                            source.backup(target)
                        finally:
                            target.close()
                            source.close()
                        raw = snapshot.read_bytes()
                        archive.writestr("state.sqlite3", raw)
                        manifest["state.sqlite3"] = hashlib.sha256(raw).hexdigest()
                archive.writestr(
                    "manifest.json",
                    json.dumps(
                        {
                            "version": 2 if any(n.startswith("posix/") for n in manifest) else 1,
                            "created": datetime.now(UTC).isoformat(),
                            "files": manifest,
                        },
                        ensure_ascii=False,
                    ),
                )
            with zipfile.ZipFile(temporary) as archive:
                _contents(archive)
            with open(temporary, "rb") as stream:
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
            directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return destination

    @staticmethod
    def verify(archive_path: Path) -> dict[str, object]:
        try:
            with zipfile.ZipFile(archive_path) as archive:
                manifest, targets = _contents(archive)
                for name, digest in manifest["files"].items():
                    _checked_read(archive, name, digest)
                return {"files": len(targets), "created": manifest.get("created")}
        except VaultError:
            raise
        except (zipfile.BadZipFile, KeyError, ValueError, TypeError) as exc:
            raise VaultError("Backup verification failed") from exc

    @staticmethod
    def restore(archive_path: Path, destination: Path) -> dict[str, str | None]:
        destination = destination.expanduser().absolute()
        if destination.exists() or destination.is_symlink():
            raise VaultError(
                "Restore destination must not exist; existing vaults are never replaced"
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive_path) as archive:
            manifest, targets = _contents(archive)
            # Verify before publishing restored files. No extractall and no overwrites.
            staging = Path(tempfile.mkdtemp(prefix=".memory-restore-", dir=destination.parent))
            try:
                (staging / "vault").mkdir(mode=0o700)
                for name, digest in manifest["files"].items():
                    raw = _checked_read(archive, name, digest)
                    target = staging / targets[name]
                    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with target.open("xb") as stream:
                        stream.write(raw)
                    target.chmod(0o600)
                if destination.exists():
                    raise VaultError("Restore destination appeared during restore")
                staging.rename(destination)
            finally:
                if staging.exists():
                    shutil.rmtree(staging)
        return {
            "vault": str(destination / "vault"),
            "state": str(destination / "state.sqlite3") if "state.sqlite3" in targets else None,
        }
