"""Isolated CPU inference. stdin is a verified, seekable media handle."""
import json
import os
import sys
from typing import Any, BinaryIO, Iterator

import av
import numpy as np

RATE = 16000
WINDOW = 120 * RATE


def deny_external(*args: Any) -> None:
    raise OSError("External media references are disabled.")


def blocks(source: BinaryIO, demux: str) -> Iterator[np.ndarray]:
    # Select the demuxer explicitly and disable secondary opens, including playlists.
    with av.open(source, mode="r", format=demux, io_open=deny_external,
                 options={"protocol_whitelist": "none"}) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        pending = bytearray()
        for frame in container.decode(audio=0):
            frame.pts = None
            for out in resampler.resample(frame):
                pending.extend(out.to_ndarray().tobytes())
            while len(pending) >= 2 * WINDOW:
                yield samples(pending[:2 * WINDOW])
                del pending[:2 * WINDOW]
        for out in resampler.resample(None):
            pending.extend(out.to_ndarray().tobytes())
        if pending:
            yield samples(pending)


def samples(data: bytearray) -> np.ndarray:
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def recognize(path: str, demux: str, language: str) -> None:
    stream = blocks(sys.stdin.buffer, demux)
    audio = next(stream, None)
    if audio is None:
        raise ValueError("No audio.")
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      HF_HUB_DISABLE_IMPLICIT_TOKEN="1", TOKENIZERS_PARALLELISM="false")
    from faster_whisper import WhisperModel

    model = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=2,
                         local_files_only=True)
    offset = 0.0
    while audio is not None:
        segments, _ = model.transcribe(audio, language=language or None, vad_filter=True)
        for segment in segments:
            if text := segment.text.strip():
                emit([offset + segment.start, offset + segment.end, text])
        offset += len(audio) / RATE
        emit(offset)
        audio = next(stream, None)


def emit(data: object) -> None:
    print(json.dumps(data, allow_nan=False), flush=True)


if __name__ == "__main__":
    recognize(sys.argv[1], sys.argv[2], sys.argv[3])
