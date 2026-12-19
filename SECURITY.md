# Security

Grant a dedicated local folder that only trusted users can change. Include
trusted recordings only. Keep the server, PyAV and your client up to date.
The server runs with your account's permissions. It is not a sandbox for
hostile codecs, other processes editing the same directory or shared mounts.

The client cannot change grants. Inputs must be ordinary files with supported
suffixes. Directory links below a grant, hard-linked recordings, network path
syntax and device paths are refused. The worker receives an open file and
rejects secondary media opens. New files are staged in the recording folder.
A crash can leave a temporary file containing private text. Check access to
the folder and any sync or backup services.

Trust only model folders you control. Existing Suite weights are used as
local files. The download tool checks pinned SHA-256 digests before installing
into a separate user cache. Review tool calls, especially downloads, before
approving them. A client with other file tools can independently read files.

Please report security problems privately through
[GitHub security advisories](https://github.com/Milomilo777/whisper-transcriber-mcp/security/advisories/new).
Include versions and a minimal reproduction with synthetic data. Leave out
private recordings, transcripts and credentials.
