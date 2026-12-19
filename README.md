# Whisper Transcriber MCP

Ask your assistant to turn a local recording into text or subtitles. Choose
TXT, SRT, WebVTT or timestamped JSON, including several in one request.
The server saves new UTF-8 files beside the recording and returns their paths.
It runs on your CPU with [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
No app, account, API key or separate FFmpeg install is needed.

## Install

**Claude Desktop:** download
[whisper-transcriber-mcp.mcpb](https://github.com/Milomilo777/whisper-transcriber-mcp/releases/latest/download/whisper-transcriber-mcp.mcpb),
open Settings → Extensions → Advanced settings → Install Extension and pick the
file. Claude asks which folder it may use. The file is not signed.

**Other clients:**

Choose a folder just for recordings. The assistant can request transcription
of files there and in its subfolders. Keep private files elsewhere.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/)
and Git. Replace `FOLDER` with the full path to an existing folder. On Windows,
use forward slashes in JSON. Run the server command once to cache the
dependencies if your client times out during installation. Press Ctrl+C
when it starts waiting for input.

```sh
uvx --python 3.12 --from git+https://github.com/Milomilo777/whisper-transcriber-mcp.git@v0.1.0 whisper-transcriber-mcp --allow "FOLDER"
```

[Claude Code](https://code.claude.com/docs/en/mcp)

```sh
claude mcp add --transport stdio whisper -- uvx --python 3.12 --from git+https://github.com/Milomilo777/whisper-transcriber-mcp.git@v0.1.0 whisper-transcriber-mcp --allow "FOLDER"
```

[Codex](https://developers.openai.com/codex/mcp/)

```sh
codex mcp add whisper -- uvx --python 3.12 --from git+https://github.com/Milomilo777/whisper-transcriber-mcp.git@v0.1.0 whisper-transcriber-mcp --allow "FOLDER"
```

[Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) and [Cursor](https://cursor.com/docs/mcp) — Add this command to
`claude_desktop_config.json` or `~/.cursor/mcp.json`.
Merge the `whisper` entry if you already have servers.

```json
{
  "mcpServers": {
    "whisper": {
      "command": "uvx",
      "args": [
        "--python", "3.12", "--from",
        "git+https://github.com/Milomilo777/whisper-transcriber-mcp.git@v0.1.0",
        "whisper-transcriber-mcp", "--allow", "FOLDER"
      ]
    }
  }
}
```

Restart your client. Replace `@v0.1.0` with a newer version to update.
You can repeat `--allow` for more folders. Use absolute recording paths then.

## Try it

1. “List my installed models. If tiny is missing, download it from Hugging Face and tell me when it’s ready.”
2. “Transcribe interview.mp3 with tiny. Save plain text and SRT. Check until done and show me both paths.”
3. “Make Persian WebVTT subtitles for lesson.mp4 using language fa. Check progress every few seconds.”

Only `download_model` fetches weights. The server checks the default
[Whisper Transcriber Suite](https://github.com/Milomilo777/whisper-transcriber-suite)
cache for compatible models first. For a moved library, append
`--model-root "MODELS"` to the command with the path containing
`models--Systran--…` folders. The default model is multilingual tiny.

## Privacy and limits

- Local stdio only. No listener, uploads or telemetry. Your client sees paths
  and status. It may send your prompts and tool results to its provider.
  Downloads contact Hugging Face. Git and uv may access the network on startup.
- `transcribe` returns a job ID right away. Follow it with `job_status` or
  stop it with `cancel_job`. One job runs at a time. Saving cannot be cancelled.
  Keep the client open. Restarting loses job history and interrupts active work.
  Completed files keep their unique names. Existing files are never replaced.
- Try MP3, WAV, FLAC, AAC, Ogg, Opus, M4A, MP4, MOV, MKV or WebM.
  Use ordinary local files on a disk supporting hard links on macOS and Linux.
  See [security notes](SECURITY.md) before granting access.
- Only the first audio track is used. Times follow decoded audio, so video
  delays or gaps may need adjustment. Speech can be missed at two-minute
  block boundaries. Review names, wording and timing before sharing.
- For editing, speaker labels or batches, use the full Suite.

## Development

Run `python -m pip install ".[dev]"`, `python -m pytest` and `python -m pyright`.
Tests need no model. Build the extension with `python build_bundle.py`.
The model catalog and folder conventions come from Whisper Transcriber Suite.
See [LICENSE](LICENSE) for BSD-3-Clause terms.
