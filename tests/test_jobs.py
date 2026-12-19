import asyncio
import io
import json
import os
import sys
import wave
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from whisper_transcriber_mcp import models, worker
from whisper_transcriber_mcp.jobs import Job, Jobs
from whisper_transcriber_mcp.media import Grant, Media

TEXT = "این گفت‌وگو <صدا> & 聲音"


@pytest.fixture
def jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Jobs:
    monkeypatch.setattr(models, "CACHE", tmp_path / "cache")
    root = Grant.create(tmp_path)
    (root.path / "録音.mp3").write_bytes(b"not an mp3")
    return Jobs([root], root.path / "hub")


def install(hub: Path) -> Path:
    folder = hub / "models--Systran--faster-whisper-tiny"
    folder.mkdir(parents=True)
    for file in models.CATALOG["tiny"]["files"]:
        (folder / file).write_bytes(b"fixture")
    return folder


def test_missing_model_never_starts_download(jobs: Jobs, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WTS_PROFILE_DIR", str(jobs.hub.parent))
    assert models.suite_models() == jobs.hub.parent / "cache" / "models"
    folder = install(jobs.hub)
    (folder / "tokenizer.json").write_bytes(b"")
    async def missing() -> None:
        with pytest.raises(ValueError, match="missing"):
            jobs.call("transcribe", {"path": "録音.mp3"})

    with monkeypatch.context() as patch:
        patch.setattr(Job, "worker", AsyncMock(return_value=[]))
        asyncio.run(missing())
    assert not jobs.task and not models.CACHE.exists()
    (folder / "tokenizer.json").write_text("{}")
    assert jobs.call("list_models", {})["installed"] == ["tiny"]
    assert jobs.call("download_model", {"model": "tiny"})["state"] == "installed"


def test_download_verifies_integrity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib
    from urllib import request

    urls = []

    def fixture(url: str, timeout: int) -> io.BytesIO:
        urls.append(url)
        return io.BytesIO(b"weights")

    monkeypatch.setattr(request, "urlopen", fixture)
    entry = models.CATALOG["tiny"]
    files = {"model.bin": "0" * 64}
    monkeypatch.setitem(entry, "files", files)
    with pytest.raises(ValueError, match="integrity"):
        models.download("tiny", tmp_path)
    files["model.bin"] = hashlib.sha256(b"weights").hexdigest()
    with pytest.raises(FileExistsError):
        models.download("tiny", tmp_path)
    other = tmp_path / "fresh"
    other.mkdir()
    models.download("tiny", other)
    assert (other / "model.bin").read_bytes() == b"weights"
    assert urls == [f"https://huggingface.co/{entry['repo']}/resolve/{entry['revision']}/model.bin"] * 3


def test_broken_recording_fails_job(jobs: Jobs) -> None:
    install(jobs.hub)

    async def run() -> None:
        result = jobs.call("transcribe", {"path": "録音.mp3"})
        assert jobs.task
        await asyncio.wait_for(jobs.task, 30)
        status = jobs.call("job_status", {"job_id": result["job_id"]})
        assert status["state"] == "failed" and status["error"]
        assert not status["outputs"]

    asyncio.run(run())


def test_bounded_decoder_and_no_external_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(OSError, match="External"):
        worker.deny_external("external")
    with pytest.raises(Exception):
        list(worker.blocks(io.BytesIO(b"#EXTM3U\nother.mp3\n"), "mp3"))
    monkeypatch.setattr(worker, "WINDOW", 8000)
    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(36000))
    audio.seek(0)
    assert [len(block) for block in worker.blocks(audio, "wav")] == [8000, 8000, 2000]


def test_cancel_running_duplicate_refused(jobs: Jobs, monkeypatch: pytest.MonkeyPatch) -> None:
    install(jobs.hub)
    monkeypatch.setattr(Job, "worker", AsyncMock(return_value=[]))

    async def run() -> None:
        jobs.call("transcribe", {"path": "録音.mp3"})
        with pytest.raises(ValueError, match="active"):
            jobs.call("transcribe", {"path": "録音.mp3"})
        await jobs.close()

    asyncio.run(run())


def test_cancel_running_process(jobs: Jobs, monkeypatch: pytest.MonkeyPatch) -> None:
    install(jobs.hub)
    spawn = asyncio.create_subprocess_exec
    started = asyncio.Event()
    children: list[asyncio.subprocess.Process] = []

    async def sleeper(*args: Any, **kwargs: Any) -> asyncio.subprocess.Process:
        child = await spawn(sys.executable, "-I", "-c", "import time; time.sleep(8)", **kwargs)
        children.append(child)
        started.set()
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", sleeper)

    async def run() -> None:
        args = {"path": "録音.mp3"}
        first = jobs.call("transcribe", args)
        assert first["state"] == "running"
        await asyncio.wait_for(started.wait(), 5)
        ref = {"job_id": first["job_id"]}
        assert jobs.call("cancel_job", ref)["state"] == "cancelling"
        assert jobs.task
        await asyncio.wait_for(jobs.task, 3)
        assert children[0].returncode
        result = jobs.call("job_status", ref)
        assert result["state"] == "cancelled" and not result["outputs"]
        jobs.call("transcribe", args)
        await jobs.close()
        assert len(children) == 1

    asyncio.run(run())


def test_outputs_before_success(jobs: Jobs, monkeypatch: pytest.MonkeyPatch) -> None:
    install(jobs.hub)
    monkeypatch.setattr(Job, "worker", AsyncMock(return_value=[(3599.9999, 3600., TEXT)]))
    save = Media.save

    def checked(self: Media, name: str, content: str) -> str:
        assert next(reversed(jobs.history.values())).state == "saving"
        return save(self, name, content)

    monkeypatch.setattr(Media, "save", checked)

    async def run() -> None:
        result = jobs.call("transcribe", dict(path="録音.mp3", formats=["txt", "srt", "vtt", "json"]))
        assert jobs.task
        await jobs.task
        ref = {"job_id": result["job_id"]}
        status = jobs.call("cancel_job", ref)
        assert status["state"] == "done" and TEXT not in str(status)
        txt, srt, vtt, data = [Path(path).read_text(encoding="utf-8") for path in status["outputs"]]
        assert txt == TEXT + "\n" and json.loads(data)[0]["text"] == TEXT
        assert srt.startswith("1\n01:00:00,000 --> 01:00:00,001\n")
        assert vtt.startswith("WEBVTT\n\n01:00:00.000 --> 01:00:00.001\n")
        assert "&lt;صدا&gt; &amp;" in vtt and "<صدا> &" in srt
        with pytest.raises(ValueError, match="Unknown"):
            Jobs(jobs.grants, jobs.hub).call("job_status", ref)
        monkeypatch.setattr(Media, "save", lambda *_: os.stat(jobs.hub / "missing"))
        second = jobs.call("transcribe", {"path": "録音.mp3"})
        await jobs.task
        assert jobs.history[second["job_id"]].state == "failed"

    asyncio.run(run())


def test_real_stdio_protocol_and_schema(jobs: Jobs) -> None:
    # A missing model must not mask invalid arguments accepted by the server.
    install(jobs.hub)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-c", "from whisper_transcriber_mcp.server import main; main()",
              "--allow", str(jobs.grants[0].path), "--model-root", str(jobs.hub)],
        env={"LOCALAPPDATA": str(jobs.hub), "XDG_CACHE_HOME": str(jobs.hub),
             "HOME": str(jobs.hub)})

    async def run() -> None:
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
            await client.initialize()
            assert len((await client.list_tools()).tools) == 5
            models_result = await client.call_tool("list_models", {})
            assert models_result.structuredContent and "tiny" in models_result.structuredContent["installed"]
            assert (await client.call_tool("list_models", {"allow": "."})).isError
            for args in [{"path": "../外.mp3"}, {"path": "録音.mp3", "model": "../remote"},
                         {"path": "録音.mp3", "allow": "."}, {"path": "録音.mp3", "formats": ["../x"]}]:
                assert (await client.call_tool("transcribe", args)).isError

    asyncio.run(run())


def test_long_unicode_filename(jobs: Jobs, monkeypatch: pytest.MonkeyPatch) -> None:
    install(jobs.hub)
    monkeypatch.setattr(Job, "worker", AsyncMock(return_value=[(0., 1., TEXT)]))
    name = "錄" * 80 + ".mp3"
    (jobs.grants[0].path / name).touch()

    async def run() -> None:
        job = jobs.call("transcribe", {"path": name})
        assert jobs.task
        await jobs.task
        status = jobs.history[job["job_id"]]
        assert status.state == "done" and len(Path(status.outputs[0]).name.encode()) <= 255

    asyncio.run(run())


def test_source_changed_before_decode(jobs: Jobs, monkeypatch: pytest.MonkeyPatch) -> None:
    install(jobs.hub)
    monkeypatch.setattr(Job, "worker", AsyncMock(return_value=[(0., 1., TEXT)]))
    original = Media.open

    def opened(self: Media) -> Any:
        file = original(self)
        with self.path.open("ab") as handle:
            handle.write(b"edited")
        return file

    monkeypatch.setattr(Media, "open", opened)

    async def run() -> None:
        job = jobs.call("transcribe", {"path": "録音.mp3"})
        assert jobs.task
        await jobs.task
        assert jobs.history[job["job_id"]].state == "failed"

    asyncio.run(run())


def test_unsafe_output_basename(jobs: Jobs) -> None:
    media = Media.select("録音.mp3", jobs.grants)
    with pytest.raises(ValueError):
        media.save("aux.txt", "forbidden")
