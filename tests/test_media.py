"""Exercise media grants and output publication without loading a model."""
from __future__ import annotations

import os
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from whisper_transcriber_mcp.media import Grant, Media


@pytest.fixture
def allowed(tmp_path: Path) -> Grant:
    folder = tmp_path / "allowed"
    folder.mkdir()
    return Grant.create(folder)


def recording(folder: Path, name: str = "recording.mp3") -> Path:
    path = folder / name
    path.write_bytes(b"recording")
    return path


@pytest.mark.parametrize(
    ("folder_name", "file_name", "content"),
    [
        ("مصاحبه‌ها", "گفت‌وگو.MP3", "این یک گفت‌وگو است.\n"),
        ("مقابلات", "تسجيل.mp3", "هذا تسجيل صوتي.\n"),
        ("錄音", "演講.mp3", "這是一段錄音。\n"),
        ("เสียง", "สัมภาษณ์.mp3", "นี่คือการสัมภาษณ์\n"),
        ("phỏng vấn", "bản ghi.mp3", "Đây là bản ghi.\n"),
        ("interviews", "recording.mp3", "An English recording.\n"),
    ],
)
def test_unicode_media_and_utf8_output(
    allowed: Grant, folder_name: str, file_name: str, content: str,
) -> None:
    folder = allowed.path / folder_name
    folder.mkdir()
    source = recording(folder, file_name)
    media = Media.select(str(source.relative_to(allowed.path)), [allowed])
    assert media.path == source
    assert media.demux == "mp3"
    with media.open() as handle:
        assert handle.read() == b"recording"
    target = source.with_suffix(".txt")
    assert media.save(target.name, content) == str(target)
    assert target.read_bytes() == content.encode("utf-8")
    assert set(folder.iterdir()) == {source, target}


def test_only_existing_absolute_directories_can_be_grants(allowed: Grant) -> None:
    for path in (Path("relative"), allowed.path / "missing", recording(allowed.path)):
        with pytest.raises(ValueError, match="existing absolute"):
            Grant.create(path)
    assert Grant.create(allowed.path).path == allowed.path


def test_direct_sibling_with_same_prefix_is_outside_grant(allowed: Grant) -> None:
    sibling = allowed.path.with_name(allowed.path.name + "-private")
    sibling.mkdir()
    outside = recording(sibling, "حریم‌خصوصی.mp3")
    with pytest.raises(ValueError, match="allowed folder"):
        Media.select(str(outside), [allowed])
    inside = recording(allowed.path, outside.name)
    with Media.select(str(inside), [allowed]).open() as handle:
        assert handle.read() == b"recording"


@pytest.mark.parametrize("separator", ["/", "\\"])
def test_traversal_is_rejected_even_back_into_grant(allowed: Grant, separator: str) -> None:
    source = recording(allowed.path, "訪問.mp3")
    raw = separator.join(("..", allowed.path.name, source.name))
    with pytest.raises(ValueError, match="traversal"):
        Media.select(raw, [allowed])
    assert Media.select(source.name, [allowed]).path == source


@pytest.mark.parametrize(
    "raw",
    [
        "//host/share/recording.mp3",
        r"\\host\share\recording.mp3",
        r"\\?\C:\Media\recording.mp3",
        r"\\.\C:\Media\recording.mp3",
        r"C:recording.mp3",
        "素描\n.mp3",
        "素描.mp3:hidden.mp3",
        "素描./recording.mp3",
        "素描 /recording.mp3",
        "NUL.mp3",
        "COM¹.mp3",
    ],
)
def test_rejects_device_drive_stream_and_ambiguous_paths(allowed: Grant, raw: str) -> None:
    with pytest.raises(ValueError, match="local path|Device names"):
        Media.select(raw, [allowed])
    source = recording(allowed.path, "素描.mp3")
    assert Media.select(source.name, [allowed]).path == source


def test_extension_allowlist_and_relative_path_with_two_grants(allowed: Grant) -> None:
    second = allowed.path.with_name("second")
    second.mkdir()
    grants = [allowed, Grant.create(second)]
    source = recording(second, "録音.webm")
    playlist = recording(allowed.path, "録音.m3u")
    with pytest.raises(ValueError, match="supported recording"):
        Media.select(str(playlist), grants)
    with pytest.raises(ValueError, match="allowed folder"):
        Media.select(source.name, grants)
    media = Media.select(str(source), grants)
    assert media.demux == "matroska"
    assert media.path == source


@pytest.fixture
def linked_directory(allowed: Grant) -> Iterator[tuple[Path, Path]]:
    target = allowed.path.with_name("private")
    target.mkdir()
    link = allowed.path / "連結"
    if os.name == "nt":
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )
        if result.returncode:
            pytest.skip("Cannot create a junction on this filesystem.")
    else:
        link.symlink_to(target, target_is_directory=True)
    try:
        yield link, target
    finally:
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()


def test_linked_directory_cannot_be_used_for_read_or_write(
    allowed: Grant, linked_directory: tuple[Path, Path],
) -> None:
    link, target = linked_directory
    source = recording(target, "外部.mp3")
    media = Media.select(str(link / source.name), [allowed])
    with pytest.raises((OSError, ValueError)):
        media.open().close()
    with pytest.raises((OSError, ValueError)):
        media.save("外部.txt", "blocked")
    assert set(target.iterdir()) == {source}
    sibling = allowed.path / "内部"
    sibling.mkdir()
    inside = recording(sibling, "外部.mp3")
    accepted = Media.select(str(inside), [allowed])
    with accepted.open() as handle:
        assert handle.read() == b"recording"
    assert Path(accepted.save("外部.txt", "allowed")).read_text(encoding="utf-8") == "allowed"


def test_symlink_file_is_rejected(allowed: Grant) -> None:
    source = recording(allowed.path.parent, "خارجي.mp3")
    link = allowed.path / source.name
    try:
        link.symlink_to(source)
    except OSError:
        pytest.skip("Creating file symlinks requires privileges on this filesystem.")
    with pytest.raises((OSError, ValueError)):
        Media.select(str(link), [allowed]).open().close()
    link.unlink()
    with Media.select(str(recording(allowed.path, source.name)), [allowed]).open() as handle:
        assert handle.read() == b"recording"


def test_hardlinked_recording_is_rejected(allowed: Grant) -> None:
    source = recording(allowed.path.parent, "เพลง.mp3")
    link = allowed.path / source.name
    try:
        link.hardlink_to(source)
    except OSError:
        pytest.skip("Hard links are unsupported on this filesystem.")
    media = Media.select(str(link), [allowed])
    with pytest.raises(ValueError, match="unlinked"):
        media.open().close()
    link.unlink()
    recording(allowed.path, source.name)
    with media.open() as handle:
        assert handle.read() == b"recording"


def test_directory_with_media_extension_is_rejected(allowed: Grant) -> None:
    source = allowed.path / "錄音.mp3"
    source.mkdir()
    media = Media.select(str(source), [allowed])
    with pytest.raises(ValueError, match="ordinary"):
        media.open().close()
    source.rmdir()
    recording(allowed.path, source.name)
    with media.open() as handle:
        assert handle.read() == b"recording"


def test_grant_cannot_be_replaced_by_a_different_directory(allowed: Grant) -> None:
    source = recording(allowed.path, "تسجيل.mp3")
    media = Media.select(str(source), [allowed])
    archived = allowed.path.with_name("original")
    allowed.path.rename(archived)
    allowed.path.mkdir()
    source.write_bytes(b"replacement directory")
    with pytest.raises(ValueError, match="Granted directory changed"):
        media.open().close()
    with pytest.raises(ValueError, match="Granted directory changed"):
        media.save("تسجيل.txt", "blocked")
    assert not (allowed.path / "تسجيل.txt").exists()
    replacement = Grant.create(allowed.path)
    with Media.select(str(source), [replacement]).open() as handle:
        assert handle.read() == b"replacement directory"


def test_open_checks_identity_again_after_path_lookup(
    allowed: Grant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = recording(allowed.path, "bản ghi.mp3")
    replacement = source.with_name("replacement")
    replacement.write_bytes(b"replacement")
    media = Media.select(str(source), [allowed])
    original_open = os.open

    def replace_then_open(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int, mode: int = 0o777, *, dir_fd: int | None = None,
    ) -> int:
        if Path(os.fsdecode(path)).name == source.name and replacement.exists():
            replacement.replace(source)
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", replace_then_open)
    with pytest.raises(ValueError, match="Recording changed"):
        media.open().close()
    assert source.read_bytes() == b"replacement"
    with media.open() as handle:
        assert handle.read() == b"replacement"


def test_published_target_is_never_overwritten(allowed: Grant) -> None:
    source = recording(allowed.path, "گفت‌وگو.mp3")
    media = Media.select(str(source), [allowed])
    target = source.with_suffix(".srt")
    target.write_bytes("موجود".encode())
    original = target.stat()
    with pytest.raises(FileExistsError):
        media.save(target.name, "new text")
    assert target.read_bytes() == "موجود".encode()
    assert os.path.samestat(original, target.stat())
    assert set(allowed.path.iterdir()) == {source, target}
    new = target.with_stem("گفت‌وگو-۲")
    assert Path(media.save(new.name, "new text")) == new
    assert new.read_text(encoding="utf-8") == "new text"


def test_collision_after_staging_keeps_existing_target(
    allowed: Grant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = recording(allowed.path, "คำพูด.mp3")
    media = Media.select(str(source), [allowed])
    target = source.with_suffix(".txt")
    sync = os.fsync

    def sync_with_collision(fd: int) -> None:
        sync(fd)
        with target.open("xb") as current:
            current.write(b"other writer")

    monkeypatch.setattr(os, "fsync", sync_with_collision)
    with pytest.raises(FileExistsError):
        media.save(target.name, "blocked")
    assert target.read_bytes() == b"other writer"
    assert set(allowed.path.iterdir()) == {source, target}


def test_failed_flush_cleans_owned_stage(allowed: Grant, monkeypatch: pytest.MonkeyPatch) -> None:
    source = recording(allowed.path, "سخن‌رانی.mp3")
    media = Media.select(str(source), [allowed])
    target = source.with_suffix(".txt")

    def interrupted_flush(_: int) -> None:
        raise OSError("Disk write was interrupted.")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", interrupted_flush)
        with pytest.raises(OSError, match="Disk write was interrupted"):
            media.save(target.name, "partial write")
    assert set(allowed.path.iterdir()) == {source}
    media.save(target.name, "healthy write")
    assert target.read_text(encoding="utf-8") == "healthy write"


def test_replaced_stage_is_neither_published_nor_deleted(
    allowed: Grant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = recording(allowed.path, "會議.mp3")
    media = Media.select(str(source), [allowed])
    target = source.with_suffix(".txt")
    marker = source.with_name("unrelated")
    marker.write_bytes(b"unrelated")
    original_stat = os.stat

    def replace_then_stat(
        path: int | str | bytes | os.PathLike[str] | os.PathLike[bytes],
        *, dir_fd: int | None = None, follow_symlinks: bool = True,
    ) -> os.stat_result:
        if not follow_symlinks and not isinstance(path, int):
            name = Path(os.fsdecode(path)).name
            if name.startswith(".transcript-") and marker.exists():
                marker.replace(allowed.path / name)
        return original_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(os, "stat", replace_then_stat)
    with pytest.raises(ValueError, match="Export changed"):
        media.save(target.name, "blocked")
    assert not target.exists()
    staged, = allowed.path.glob(".transcript-*.tmp")
    assert staged.read_bytes() == b"unrelated"


def test_export_name_cannot_target_outside_recording_directory(allowed: Grant) -> None:
    source = recording(allowed.path, "演講.mp3")
    media = Media.select(str(source), [allowed])
    with pytest.raises(ValueError, match="Invalid output name"):
        media.save("../演講.srt", "blocked")
    assert not (allowed.path.parent / "演講.srt").exists()
    assert Path(media.save("演講.srt", "allowed")).read_text(encoding="utf-8") == "allowed"


@pytest.mark.skipif(os.name == "nt", reason="Windows does not provide os.mkfifo.")
def test_fifo_is_rejected_without_opening_it(allowed: Grant) -> None:
    source = allowed.path / "حديث.mp3"
    make_fifo = getattr(os, "mkfifo")
    make_fifo(source)
    assert stat.S_ISFIFO(source.lstat().st_mode)
    with pytest.raises(ValueError, match="ordinary"):
        Media.select(str(source), [allowed]).open().close()
