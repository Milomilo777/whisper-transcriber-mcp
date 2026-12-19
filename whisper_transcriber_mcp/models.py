"""Fixed model sources. Only the explicit download worker has a network path."""
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

from platformdirs import user_cache_path

CATALOG: dict[str, Any] = json.loads(Path(__file__).with_suffix(".json").read_bytes())
CACHE = user_cache_path("whisper-transcriber-mcp", appauthor=False) / "models"


def suite_models() -> Path:
    profile = os.getenv("WTS_PROFILE_DIR", "").strip()
    cache = (Path(profile) / "cache" if profile else
             user_cache_path("WhisperTranscriberSuite", appauthor=False))
    return cache / "models"


def locate(model: str, hub: Path) -> Path | None:
    entry = CATALOG[model]
    suite = hub / ("models--Systran--" + entry["repo"].split("/")[1])
    for folder in (suite, CACHE / model):
        if all((folder / f).is_file() and (folder / f).stat().st_size
               for f in entry["files"]):
            return folder.absolute()
    return None


def download(model: str, folder: Path) -> None:
    entry = CATALOG[model]
    base = f"https://huggingface.co/{entry['repo']}/resolve/{entry['revision']}"
    for name, expected in entry["files"].items():
        digest = hashlib.sha256()
        with urllib.request.urlopen(f"{base}/{name}", timeout=60) as response:
            with (folder / name).open("xb") as file:
                while block := response.read(1024 * 1024):
                    file.write(block)
                    digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError("Model integrity check failed.")


if __name__ == "__main__":
    download(sys.argv[1], Path(sys.argv[2]))
