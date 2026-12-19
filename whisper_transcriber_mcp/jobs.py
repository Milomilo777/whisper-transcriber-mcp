"""One process at a time. State transitions run on the MCP event loop."""
import asyncio
import json
import os
import secrets
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

from . import models
from .formats import Segment, render
from .media import Grant, Media


@dataclass
class Job:
    model: str
    job_id: str = field(default_factory=lambda: secrets.token_hex(8))
    state: str = "running"
    seconds: float = 0
    outputs: list[str] = field(default_factory=list)
    error: str = ""
    process: asyncio.subprocess.Process | None = None

    def status(self) -> dict[str, Any]:
        return dict(job_id=self.job_id, state=self.state, model=self.model,
                    seconds_processed=self.seconds, outputs=self.outputs.copy(), error=self.error)

    def cancel(self) -> None:
        if self.state == "running":
            self.state = "cancelling"
            if self.process and self.process.returncode is None:
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass

    async def worker(self, script: str, args: list[str], source: BinaryIO | None) -> list[Segment]:
        child = await asyncio.create_subprocess_exec(
            sys.executable, "-I", str(Path(__file__).with_name(script)), *args,
            stdin=source if source else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.process = child
        segments: list[Segment] = []
        try:
            if self.state == "cancelling":
                return []
            assert child.stdout is not None
            async for line in child.stdout:
                record = json.loads(line)
                if isinstance(record, list):
                    start, end, text = record
                    segments.append((start, end, text))
                    self.seconds = end
                else:
                    self.seconds = record
            if await child.wait():
                raise RuntimeError
            return segments
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
            self.process = None

    async def run(self, media: Media | None, folder: Path | None,
                  formats: list[str], language: str) -> None:
        failure = "Download failed. Check connectivity, disk space and the model cache."
        try:
            if self.state == "cancelling":
                return
            if media is None:
                models.CACHE.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=models.CACHE) as tmp:
                    await self.worker("models.py", [self.model, tmp], None)
                    if self.state == "running":
                        Path(tmp).rename(models.CACHE / self.model)
            else:
                failure = "Check the allowed folder, recording, model and language."
                with media.open() as file:
                    before = os.fstat(file.fileno())
                    segments = await self.worker("worker.py", [str(folder), media.demux, language], file)
                    with media.open() as current:
                        after = os.fstat(current.fileno())
                    if (not os.path.samestat(before, after) or before.st_size != after.st_size
                            or before.st_mtime_ns != after.st_mtime_ns):
                        raise ValueError
                if self.state == "cancelling":
                    return
                if not segments:
                    failure = "No speech found. Check the recording."
                    raise ValueError
                failure = "Could not save all files. Check space, permissions and existing names."
                self.state = "saving"
                for fmt in formats:
                    name = f"{media.path.stem}.{self.job_id}.{fmt}"
                    if len(name.encode("utf-8")) > 255:
                        name = f"transcript.{self.job_id}.{fmt}"
                    content = await asyncio.to_thread(render, segments, fmt)
                    self.outputs.append(await asyncio.to_thread(media.save, name, content))
            self.state = "cancelled" if self.state == "cancelling" else "done"
        except Exception:
            if self.state != "cancelling":
                self.state, self.error = "failed", failure
        finally:
            if self.state == "cancelling":
                self.state = "cancelled"


class Jobs:
    def __init__(self, grants: list[Grant], hub: Path):
        self.grants = grants
        self.hub = hub
        self.history: dict[str, Job] = {}
        self.task: asyncio.Task[None] | None = None

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "list_models":
            installed = [m for m in models.CATALOG if models.locate(m, self.hub)]
            return dict(installed=installed, available=list(models.CATALOG))
        if name in ("job_status", "cancel_job"):
            job = self.history.get(args["job_id"])
            if not job:
                raise ValueError("Unknown or expired job in this session.")
            if name == "cancel_job":
                job.cancel()
            return job.status()
        if name not in ("transcribe", "download_model"):
            raise ValueError("Unknown tool.")
        if self.task and not self.task.done():
            raise ValueError("A job is active. Wait for completion or cancel it first.")
        model = args.get("model", "tiny")
        folder = models.locate(model, self.hub)
        media = None
        if name == "transcribe":
            media = Media.select(args["path"], self.grants)
            if folder is None:
                raise ValueError(f"{model} missing. Ask before calling download_model or use list_models.")
        elif folder:
            return dict(state="installed", model=model)
        job = Job(model)
        if len(self.history) >= 64:
            del self.history[next(iter(self.history))]
        self.history[job.job_id] = job
        self.task = asyncio.create_task(job.run(media, folder, args.get("formats", ["txt"]),
                                                args.get("language", "")))
        return job.status()

    async def close(self) -> None:
        if self.task:
            next(reversed(self.history.values())).cancel()
            await self.task
