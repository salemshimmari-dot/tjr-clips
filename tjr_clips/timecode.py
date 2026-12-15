"""Parse and format timestamps."""

from __future__ import annotations


def parse_time(value: str | float | int) -> float:
    """Parse '83', '83.5', '1:23', '01:02:03.5' or '1h2m3s' into seconds."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower().replace(",", ".")
    if not text:
        raise ValueError("empty timestamp")
    if any(unit in text for unit in "hms") and ":" not in text:
        total = 0.0
        number = ""
        for char in text:
            if char.isdigit() or char == ".":
                number += char
            elif char in "hms":
                if not number:
                    raise ValueError(f"bad timestamp: {value!r}")
                total += float(number) * {"h": 3600, "m": 60, "s": 1}[char]
                number = ""
            else:
                raise ValueError(f"bad timestamp: {value!r}")
        if number:
            total += float(number)
        return total
    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError(f"bad timestamp: {value!r}")
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    return total


def format_ass_time(seconds: float) -> str:
    """Format seconds as an ASS timestamp (H:MM:SS.cc)."""
    seconds = max(0.0, seconds)
    centis = int(round(seconds * 100))
    hours, centis = divmod(centis, 360000)
    minutes, centis = divmod(centis, 6000)
    secs, centis = divmod(centis, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def format_label(seconds: float) -> str:
    """Format seconds for file names, e.g. 1h02m03s."""
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m{secs:02d}s"
    return f"{minutes}m{secs:02d}s"
