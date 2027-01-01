from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import stat
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import yaml

from .config import Settings
from .models import Chunk, Note


class VaultError(ValueError):
    pass


class FrontmatterLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                if key in mapping:
                    raise VaultError("Duplicate YAML frontmatter key")
                mapping[key] = self.construct_object(value_node, deep=deep)
            except TypeError as exc:
                raise VaultError("Invalid YAML mapping key") from exc
        return mapping


def strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    if value is None:
        return ()
    raise VaultError("tags and aliases must be a string or a list of strings")


def markdown_lines(text: str, *, keepends: bool = False) -> Iterator[tuple[str, bool]]:
    """Yield physical lines and whether they belong to a fenced code example."""
    fence = None
    for line in text.splitlines(keepends=keepends):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif marker[1].startswith(fence) and not line[marker.end() :].strip():
                fence = None
        yield line, marker is not None or fence is not None


def chunk_markdown(text: str, offset: int, size: int) -> tuple[Chunk, ...]:
    chunks: list[Chunk] = []
    heading = ""
    block: list[str] = []
    start = offset + 1
    length = 0

    def flush(end: int) -> None:
        if block and "".join(block).strip():
            chunks.append(Chunk(heading, "".join(block), start, end))

    for number, (line, fenced) in enumerate(markdown_lines(text, keepends=True), offset + 1):
        is_heading = not fenced and re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
        if is_heading or (length >= size and not fenced):
            flush(number - 1)
            block, length, start = [], 0, number
        if is_heading:
            heading = is_heading.group(1)
        # Long lines/fenced code are bounded too; line references may overlap.
        for piece_start in range(0, len(line), size):
            piece = line[piece_start : piece_start + size]
            if length + len(piece) > size and block:
                flush(number if piece_start else number - 1)
                block, length, start = [], 0, number
            block.append(piece)
            length += len(piece)
    flush(offset + len(text.splitlines()))
    return tuple(chunks)


class Vault:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.vault

    def _visible(self, relative: str) -> bool:
        path = PurePosixPath(relative)
        return (
            not path.is_absolute()
            and bool(path.parts)
            and not any(part in ("..", ".") or part.startswith(".") for part in path.parts)
            and not any(fnmatch.fnmatchcase(relative, pattern) for pattern in self.settings.exclude)
        )

    def permitted(self, relative: str) -> bool:
        return PurePosixPath(relative).suffix.lower() == ".md" and self._visible(relative)

    def ensure_parent(self, relative: str) -> None:
        """Create note directories without following symlinks or leaving the vault."""
        if not self.permitted(relative):
            raise VaultError("Invalid or excluded note path")
        directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in PurePosixPath(relative).parts[:-1]:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=directory)
                except FileExistsError:
                    pass
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                )
                os.close(directory)
                directory = child
        except OSError as exc:
            raise VaultError("Cannot create note directories safely") from exc
        finally:
            os.close(directory)

    def paths(self, *, include_attachments: bool = False) -> list[str]:
        paths: list[str] = []
        if not self.root.is_dir():
            raise VaultError("Vault is unavailable; index has not been changed")

        def fail(error: OSError) -> None:
            raise VaultError("Cannot scan vault; index has not been changed") from error

        for base, directories, files in os.walk(self.root, followlinks=False, onerror=fail):
            directories[:] = sorted(
                d
                for d in directories
                if not d.startswith(".") and not (Path(base) / d).is_symlink()
            )
            for name in sorted(files):
                file = Path(base) / name
                relative = file.relative_to(self.root).as_posix()
                if self.permitted(relative):
                    paths.append(relative)
                elif include_attachments and self._visible(relative):
                    try:
                        if stat.S_ISREG(file.lstat().st_mode):
                            paths.append(relative)
                    except FileNotFoundError:
                        continue  # Removed during the scan.
                    except OSError as exc:
                        fail(exc)
        return paths

    def _read(self, relative: str) -> bytes:
        if not self.permitted(relative):
            raise VaultError("Note is excluded or its path is invalid")
        # Walk using directory descriptors: no symlinks, including during concurrent renames.
        directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            parts = PurePosixPath(relative).parts
            for part in parts[:-1]:
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                )
                os.close(directory)
                directory = child
            descriptor = os.open(
                parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
            with os.fdopen(descriptor, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise VaultError("Only regular files are supported")
                raw = stream.read(self.settings.max_note_bytes + 1)
            if len(raw) > self.settings.max_note_bytes:
                raise VaultError("Note exceeds max_note_bytes")
            return raw
        finally:
            os.close(directory)

    def read(self, relative: str) -> Note:
        try:
            raw = self._read(relative)
            text = raw.decode("utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise VaultError("Note cannot be read safely as UTF-8") from exc
        body = text
        metadata = {}
        offset = 0
        lines = text.splitlines(keepends=True)
        if lines and lines[0].strip() == "---":
            # Indented separators can be part of a YAML multiline value.
            end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
            if end is None:
                raise VaultError("Unterminated YAML frontmatter")
            try:
                header = "".join(lines[1:end])
                if len(header.encode()) > 64_000:
                    raise VaultError("Frontmatter exceeds 64 KB")
                if any(isinstance(token, yaml.tokens.AliasToken) for token in yaml.scan(header)):
                    raise VaultError("YAML aliases are not supported")
                metadata = yaml.load(header, Loader=FrontmatterLoader) or {}
            except VaultError:
                raise
            except (yaml.YAMLError, RecursionError, ValueError, OverflowError) as exc:
                # YAML timestamp construction can raise a calendar error directly.
                raise VaultError("Invalid YAML frontmatter") from exc
            if not isinstance(metadata, dict):
                raise VaultError("Frontmatter must be a mapping")
            offset = end + 1
            body = "".join(lines[offset:])
        # Fail closed for ambiguous privacy values, e.g. private: 'true'.
        if metadata.get("private") is not None and metadata.get("private") is not False:
            raise VaultError("Note is private")
        if metadata.get("memory_bridge") in (False, "exclude"):
            raise VaultError("Note is excluded by frontmatter")
        if "sensitivity" in metadata and not isinstance(metadata["sensitivity"], str):
            raise VaultError("sensitivity must be a string")
        if str(metadata.get("sensitivity", "")).lower() in ("private", "secret", "restricted"):
            raise VaultError("Note is excluded by sensitivity")
        # A truncated session can still parse as ordinary Markdown, even as an empty file.
        if re.fullmatch(r"02_Projects/[^/]+/Sessions/[0-9a-f]{64}\.md", relative):
            if (
                not body.strip()
                or metadata.get("type") not in ("project-checkpoint", "project-registration")
                or not metadata.get("project")
                or not metadata.get("project_id")
                or not isinstance(metadata.get("project_summary"), str)
            ):
                raise VaultError("Incomplete project session")
        identity = metadata.get("id", str(uuid.uuid5(uuid.NAMESPACE_URL, relative)))
        if not isinstance(identity, str) or not identity.strip() or len(identity) > 200:
            raise VaultError("id must be a non-empty string of at most 200 characters")
        confidence = metadata.get("confidence")
        if confidence is not None and (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= confidence <= 1
        ):
            raise VaultError("confidence must be between 0 and 1")
        title = metadata.get("title")
        if title is not None and not isinstance(title, str):
            raise VaultError("title must be a string")
        if not title:
            title = next(
                (
                    line[2:].strip()
                    for line, fenced in markdown_lines(body)
                    if not fenced and line.startswith(("# ", "#\t")) and line[2:].strip()
                ),
                PurePosixPath(relative).stem,
            )
        tags = strings(metadata.get("tags"))
        aliases = strings(metadata.get("aliases"))
        inline = re.findall(r"(?<![\w#])#([\w/-]+)", body)
        links = re.findall(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", body)
        try:
            serializable = json.loads(json.dumps(metadata, default=str))
        except (ValueError, TypeError, RecursionError) as exc:
            raise VaultError(
                "Frontmatter must not contain recursive or invalid structures"
            ) from exc
        return Note(
            relative,
            title,
            body,
            hashlib.sha256(raw).hexdigest(),
            tuple(dict.fromkeys(t.lstrip("#") for t in (*tags, *inline))),
            aliases,
            tuple(dict.fromkeys(links)),
            chunk_markdown(body, offset, self.settings.chunk_chars),
            identity,
            serializable,
            body_start_line=offset + 1,
        )

    def write_atomic(
        self,
        relative: str,
        content: str,
        expected: str | None = None,
        *,
        allow_excluded: bool = False,
    ) -> None:
        if not self.permitted(relative):
            raise VaultError("Invalid or excluded note path")
        directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        temporary = ".memory-" + str(uuid.uuid4())
        try:
            parts = PurePosixPath(relative).parts
            for part in parts[:-1]:
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                )
                os.close(directory)
                directory = child
            descriptor = os.open(
                temporary,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory,
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if expected is None:
                os.link(
                    temporary,
                    parts[-1],
                    src_dir_fd=directory,
                    dst_dir_fd=directory,
                    follow_symlinks=False,
                )
            else:
                digest = (
                    hashlib.sha256(self._read(relative)).hexdigest()
                    if allow_excluded
                    else self.read(relative).digest
                )
                if digest != expected:
                    raise VaultError("Note changed since proposal; create a new proposal")
                os.replace(temporary, parts[-1], src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        except OSError as exc:
            raise VaultError(
                "Atomic write failed; target was not intentionally overwritten"
            ) from exc
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
            os.close(directory)

    def remember(self, title: str, text: str, tags: list[str], source: str) -> str:
        if not title.strip() or len(title) > 200 or "\n" in title or "\r" in title:
            raise VaultError("title must contain 1–200 characters on one line")
        if not text.strip() or len(text.encode()) > self.settings.max_note_bytes // 2:
            raise VaultError("text is empty or too large")
        if len(tags) > 30 or any(not re.fullmatch(r"[\w/-]{1,80}", tag) for tag in tags):
            raise VaultError("Use at most 30 tags containing letters, digits, _, / or -")
        if len(source) > 500:
            raise VaultError("source exceeds 500 characters")
        now = datetime.now(UTC)
        identity = str(uuid.uuid4())
        meta = {
            "id": identity,
            "title": title,
            "created": now.isoformat(),
            "updated": now.isoformat(),
            "tags": tags,
            "source": source,
            "type": "memory",
            "confidence": 0.5,
            "status": "active",
            "sensitivity": "personal",
        }
        content = "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
        content += f"---\n\n# {title}\n\n{text.rstrip()}\n"
        if len(content.encode()) > self.settings.max_note_bytes:
            raise VaultError("Generated note exceeds max_note_bytes")
        directory = self.root / "00_Inbox"
        directory.mkdir(exist_ok=True)
        if directory.is_symlink() or directory.resolve().parent != self.root:
            raise VaultError("Inbox must be a real directory inside the vault")
        relative = f"00_Inbox/{now:%Y%m%dT%H%M%S}-{identity}.md"
        if not self.permitted(relative):
            raise VaultError("Inbox is excluded by configuration")
        self.write_atomic(relative, content)
        return relative
