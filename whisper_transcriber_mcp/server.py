import argparse
import asyncio
from pathlib import Path
from typing import Any

from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool

from .jobs import Jobs
from .media import Grant
from .models import CATALOG, suite_models


def tool(name: str, description: str, required: list[str], **params: Any) -> Tool:
    return Tool(name=name, description=description, inputSchema={
        "type": "object", "properties": params, "required": required, "additionalProperties": False})


MODEL = {"type": "string", "enum": sorted(CATALOG)}
ID = {"type": "string"}
TOOLS = [
    tool("list_models", "List installed and supported Whisper models without networking.", []),
    tool("download_model", "Only with user permission, download a model from Hugging Face. "
         "Poll job_status if a job_id is returned.", ["model"], model=MODEL),
    tool("transcribe", "Start local transcription with an installed model (default tiny). "
         "Use a path inside an allowed folder, relative if only one folder. "
         "Poll job_status for saved files beside the recording. Never downloads.",
         ["path"], path={"type": "string", "minLength": 1}, model=MODEL,
         language={"type": "string", "pattern": "^[a-z]{2,3}$",
                   "description": "Whisper language code such as fa or en. Omit to detect."},
         formats={"type": "array", "minItems": 1, "uniqueItems": True,
                  "items": {"type": "string", "enum": ["txt", "srt", "vtt", "json"]},
                  "default": ["txt"]}),
    tool("job_status", "Check progress or get saved paths when done. Poll every few seconds "
         "until done, failed or cancelled. No transcript content is returned.", ["job_id"], job_id=ID),
    tool("cancel_job", "Stop a running download or transcription. Poll until cancelled. "
         "Completed files are kept.", ["job_id"], job_id=ID),
]


async def serve(jobs: Jobs) -> None:
    server = Server("whisper-transcriber-mcp", version="0.1.0")

    @server.list_tools()
    async def tools() -> list[Tool]:
        return TOOLS

    @server.call_tool()
    async def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            return jobs.call(name, arguments)
        except OSError:
            raise ValueError("Check local folder permissions.") from None

    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        await jobs.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Whisper MCP server over stdio")
    parser.add_argument("--allow", type=Path, action="append", required=True,
                        help="Trusted absolute media folder. Repeat for more.")
    parser.add_argument("--model-root", type=Path, default=suite_models(),
                        help="Whisper Transcriber Suite model folder")
    args = parser.parse_args()
    try:
        grants = [Grant.create(path) for path in args.allow]
    except (OSError, ValueError):
        parser.error("Choose existing absolute local folders for --allow.")
    asyncio.run(serve(Jobs(grants, args.model_root)))
