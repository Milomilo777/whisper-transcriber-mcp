import html
import json

Segment = tuple[float, float, str]


def stamp(ms: int, sep: str) -> str:
    minutes, millis = divmod(ms, 60000)
    hours, minutes = divmod(minutes, 60)
    seconds, millis = divmod(millis, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}{sep}{millis:03}"


def render(segments: list[Segment], fmt: str) -> str:
    if fmt == "txt":
        return "".join(text + "\n" for _, _, text in segments)
    if fmt == "json":
        items = [dict(start=a, end=b, text=text) for a, b, text in segments]
        return json.dumps(items, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if fmt not in ("srt", "vtt"):
        raise ValueError("Unknown format.")
    vtt = fmt == "vtt"
    lines = ["WEBVTT\n\n"] if vtt else []
    sep = "." if vtt else ","
    for i, (start, end, text) in enumerate(segments, 1):
        if not vtt:
            lines.append(f"{i}\n")
        a = max(0, round(start * 1000))
        b = max(a + 1, round(end * 1000))
        lines.append(f"{stamp(a, sep)} --> {stamp(b, sep)}\n")
        line = " ".join(text.splitlines())
        # WebVTT needs entities. SubRip has none, so players would show them as text.
        lines.append((html.escape(line, quote=False) if vtt else line) + "\n\n")
    return "".join(lines)
