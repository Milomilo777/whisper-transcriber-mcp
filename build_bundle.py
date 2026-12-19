"""Build a reproducible MCPB from public files and check the Registry digest."""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path

FILES = ["manifest.json", "pyproject.toml", "launch.py", "README.md", "LICENSE", "SECURITY.md"]
PACKAGE = ["__init__.py", "formats.py", "jobs.py", "media.py", "models.json", "models.py",
           "server.py", "worker.py"]


def build() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--update", action="store_true", help="Refresh server.json for release")
    args = parser.parse_args()
    bundle = Path("dist/whisper-transcriber-mcp.mcpb")
    bundle.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(bundle, "w") as archive:
        for name in FILES + ["whisper_transcriber_mcp/" + f for f in PACKAGE]:
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, Path(name).read_bytes().replace(b"\r\n", b"\n"))
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    print(bundle, digest)
    path = Path("server.json")
    metadata = json.loads(path.read_bytes())
    package = metadata["packages"][0]
    if args.update:
        package["fileSha256"] = digest
        path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8", newline="\n")
    elif package.get("fileSha256") != digest:
        raise SystemExit("Bundle changed. Before release run build_bundle.py --update.")


if __name__ == "__main__":
    build()
