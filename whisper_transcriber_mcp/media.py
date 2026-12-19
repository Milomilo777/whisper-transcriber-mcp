"""Bind each grant to a directory identity. Workers get an open file, never a URL."""
from __future__ import annotations

import os
import re
import secrets
import stat
import sys
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import BinaryIO, Iterator

# Force a self-contained demuxer even if a playlist is given a media suffix.
DEMUX = dict(mp3="mp3", wav="wav", flac="flac", aac="aac", ogg="ogg", opus="ogg",
             mp4="mov", mov="mov", m4a="mov", mkv="matroska", webm="matroska")


def reject_special(raw: str) -> None:
    win = PureWindowsPath(raw)
    if (raw.startswith(("\\", "//")) or ".." in win.parts
            or (win.drive and (os.name != "nt" or not win.is_absolute()))
            or any(ord(c) < 32 for c in raw)):
        raise ValueError("Use a local path without traversal or control characters.")
    for part in win.parts[1 if win.anchor else 0:]:
        if (part.endswith((" ", ".")) or ":" in part
                or re.fullmatch(r"(?i)(con(in\$|out\$)?|prn|aux|nul|(?:com|lpt)[0-9¹²³])",
                                part.split(".")[0].rstrip())):
            raise ValueError("Device names, streams and ambiguous paths are unsupported.")


def pin_windows(directory: Path, stack: ExitStack) -> None:
    # Open the reparse point itself. Deny rename/delete until publication ends.
    if sys.platform != "win32":
        raise OSError("Windows only.")
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    handle = create(str(directory), 0x80, 3, None, 3, 0x02200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise OSError("Cannot lock media directory.")
    stack.callback(close, handle)
    if directory.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Linked directories are unsupported.")


@dataclass(frozen=True)
class Grant:
    path: Path
    identity: os.stat_result

    @classmethod
    def create(cls, path: Path) -> Grant:
        reject_special(str(path))
        if not path.is_absolute() or not path.is_dir():
            raise ValueError("Choose an existing absolute media folder.")
        resolved = path.resolve(strict=True)
        reject_special(str(resolved))
        return cls(resolved, resolved.stat())

    @contextmanager
    def directory(self, parent: Path) -> Iterator[int | None]:
        relative = parent.relative_to(self.path)
        with ExitStack() as stack:
            fd = None
            if os.name == "nt":
                for part in reversed([parent, *parent.parents]):
                    pin_windows(part, stack)
                if not os.path.samestat(self.identity, self.path.stat()):
                    raise ValueError("Granted directory changed.")
            else:
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                fd = os.open(self.path, flags)
                stack.callback(os.close, fd)
                if not os.path.samestat(self.identity, os.fstat(fd)):
                    raise ValueError("Granted directory changed.")
                for name in relative.parts:
                    fd = os.open(name, flags, dir_fd=fd)
                    stack.callback(os.close, fd)
            yield fd


@dataclass(frozen=True)
class Media:
    grant: Grant
    path: Path
    demux: str

    @classmethod
    def select(cls, raw: str, grants: list[Grant]) -> Media:
        reject_special(raw)
        path = Path(raw)
        if len(grants) == 1 and not path.is_absolute():
            path = grants[0].path / path
        fmt = DEMUX.get(path.suffix.lower()[1:])
        if fmt:
            for grant in grants:
                if path.parent.is_relative_to(grant.path):
                    # Use the trusted spelling, including on case-sensitive Windows volumes.
                    path = grant.path / path.relative_to(grant.path)
                    return cls(grant, path, fmt)
        raise ValueError("Choose a supported recording inside an allowed folder.")

    def open(self) -> BinaryIO:
        with self.grant.directory(self.path.parent) as fd:
            entry = self.path if fd is None else self.path.name
            before = os.stat(entry, dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or getattr(before, "st_file_attributes", 0) & 0x400):
                raise ValueError("Choose an ordinary, unlinked recording.")
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
            file = os.fdopen(os.open(entry, flags | getattr(os, "O_NOFOLLOW", 0), dir_fd=fd), "rb")
            if not os.path.samestat(before, os.fstat(file.fileno())):
                file.close()
                raise ValueError("Recording changed while opening.")
            return file

    def save(self, name: str, content: str) -> str:
        """Publish closed UTF-8 data exclusively, even on a collision after staging."""
        if not name or Path(name).name != name:
            raise ValueError("Invalid output name.")
        reject_special(name)
        with self.grant.directory(self.path.parent) as fd:
            parent = self.path.parent if fd is None else Path(".")
            stage = parent / (".transcript-" + secrets.token_hex(16) + ".tmp")
            target = parent / name
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
            handle = os.open(stage, flags, 0o600, dir_fd=fd)
            with os.fdopen(handle, "wb") as file:
                identity = os.fstat(handle)
                try:
                    file.write(content.encode("utf-8"))
                    file.flush()
                    os.fsync(handle)
                    file.close()
                    if not os.path.samestat(identity, os.stat(stage, dir_fd=fd, follow_symlinks=False)):
                        raise ValueError("Export changed.")
                    if fd is None:
                        os.rename(stage, target)  # Windows refuses an existing target.
                    else:
                        os.link(stage, target, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                finally:
                    file.close()
                    with suppress(OSError):
                        if os.path.samestat(identity, os.stat(stage, dir_fd=fd, follow_symlinks=False)):
                            os.unlink(stage, dir_fd=fd)
        return str(self.path.with_name(name))
