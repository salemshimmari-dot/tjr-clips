"""Load word timings from subtitle files or Whisper and write styled ASS captions."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .timecode import format_ass_time, parse_time


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str


@dataclass
class CaptionStyle:
    font: str = "Arial"
    font_size: int = 84
    color: str = "#FFFFFF"
    highlight_color: str = "#FFD400"
    outline_color: str = "#000000"
    outline: int = 7
    shadow: int = 2
    uppercase: bool = True
    words_per_line: int = 3
    max_chars: int = 22
    # Vertical centre of the caption, as a fraction of the frame height (0 = top).
    position: float = 0.72
    title_font_size: int = 72
    title_position: float = 0.14


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]*>")
_INLINE_TS_RE = re.compile(r"<(\d+:\d{2}:\d{2}[.,]\d{3}|\d{2}:\d{2}[.,]\d{3})>")
_CUE_TIME_RE = re.compile(
    r"(?P<start>(?:\d+:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*(?P<end>(?:\d+:)?\d{2}:\d{2}[.,]\d{3})"
)


def load_words(path: str | Path) -> list[Word]:
    """Read word timings (in source-video seconds) from .json3, .vtt or .srt."""
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    suffix = path.suffix.lower()
    if suffix == ".json3" or (suffix == ".json" and '"events"' in text[:2000]):
        return parse_json3(text)
    if suffix in {".vtt", ".srt"}:
        return parse_cues(text)
    raise ValueError(f"unsupported subtitle format: {path.name} (use .json3, .vtt or .srt)")


def _spread(start: float, end: float, tokens: list[str]) -> list[Word]:
    """Spread tokens evenly over [start, end], weighting by length."""
    tokens = [t for t in tokens if t]
    if not tokens:
        return []
    weights = [len(t) + 1 for t in tokens]
    total = sum(weights)
    words, cursor = [], start
    for token, weight in zip(tokens, weights):
        step = (end - start) * weight / total
        words.append(Word(cursor, cursor + step, token))
        cursor += step
    return words


def parse_json3(text: str) -> list[Word]:
    """Parse YouTube's json3 caption format (has per-word timing for auto captions)."""
    data = json.loads(text)
    words: list[Word] = []
    for event in data.get("events", []):
        segs = event.get("segs")
        if not segs or "tStartMs" not in event:
            continue
        event_start = event["tStartMs"] / 1000
        event_end = event_start + event.get("dDurationMs", 0) / 1000
        timed = []
        for seg in segs:
            seg_text = seg.get("utf8", "")
            if not seg_text.strip():
                continue
            timed.append((event_start + seg.get("tOffsetMs", 0) / 1000, seg_text))
        for i, (seg_start, seg_text) in enumerate(timed):
            seg_end = timed[i + 1][0] if i + 1 < len(timed) else event_end
            words.extend(_spread(seg_start, max(seg_end, seg_start + 0.05), seg_text.split()))
    return _finalise(words)


def parse_cues(text: str) -> list[Word]:
    """Parse WebVTT or SRT, using inline word timestamps where present."""
    cues = []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        match = _CUE_TIME_RE.search(lines[i])
        if not match:
            i += 1
            continue
        start, end = parse_time(match["start"]), parse_time(match["end"])
        body = []
        i += 1
        while i < len(lines) and lines[i].strip():
            body.append(lines[i])
            i += 1
        cues.append((start, end, body))

    has_inline = any(_INLINE_TS_RE.search(line) for _, _, body in cues for line in body)
    words: list[Word] = []
    previous_line = None
    for start, end, body in cues:
        if has_inline:
            # YouTube auto captions: only lines with inline timestamps are new speech;
            # the other line repeats the previous cue.
            for line in body:
                if _INLINE_TS_RE.search(line):
                    words.extend(_parse_inline_line(line, start, end))
            continue
        for line in body:
            clean = html.unescape(_TAG_RE.sub("", line)).strip()
            if not clean or clean == previous_line:
                continue
            previous_line = clean
            words.extend(_spread(start, end, clean.split()))
    return _finalise(words)


def _parse_inline_line(line: str, cue_start: float, cue_end: float) -> list[Word]:
    pieces = _INLINE_TS_RE.split(line)
    # pieces = [text, ts, text, ts, text, ...]
    chunks = [(cue_start, pieces[0])]
    for k in range(1, len(pieces), 2):
        chunks.append((parse_time(pieces[k]), pieces[k + 1]))
    words: list[Word] = []
    for idx, (chunk_start, chunk_text) in enumerate(chunks):
        chunk_end = chunks[idx + 1][0] if idx + 1 < len(chunks) else cue_end
        tokens = html.unescape(_TAG_RE.sub("", chunk_text)).split()
        words.extend(_spread(chunk_start, max(chunk_end, chunk_start + 0.05), tokens))
    return words


def _finalise(words: list[Word]) -> list[Word]:
    """Sort, drop sound tags like [Music], and stop words overlapping the next one."""
    words = sorted((w for w in words if not re.fullmatch(r"\[.*\]", w.text)), key=lambda w: w.start)
    out = []
    for i, word in enumerate(words):
        end = word.end
        if i + 1 < len(words):
            end = min(end, words[i + 1].start) if words[i + 1].start > word.start else end
        out.append(replace(word, end=max(end, word.start + 0.05)))
    return out


def words_for_clip(words: list[Word], start: float, end: float) -> list[Word]:
    """Keep words spoken inside [start, end] and make their times clip-relative."""
    duration = end - start
    out = []
    for word in words:
        mid = (word.start + word.end) / 2
        if start <= mid < end:
            out.append(Word(max(0.0, word.start - start), min(duration, word.end - start), word.text))
    return out


# --------------------------------------------------------------------------
# Whisper
# --------------------------------------------------------------------------

def transcribe(audio_path: str | Path, model_size: str = "small", language: str | None = "en") -> list[Word]:
    """Transcribe with faster-whisper; returns word timings relative to the audio file."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:  # pragma: no cover - depends on optional install
        raise RuntimeError(
            "Whisper captions need faster-whisper: pip install 'tjr-clips[whisper]'"
        ) from exc
    model = WhisperModel(model_size, device="auto", compute_type="auto")
    segments, _ = model.transcribe(str(audio_path), language=language, word_timestamps=True, vad_filter=True)
    words = []
    for segment in segments:
        for w in segment.words or []:
            if w.word.strip():
                words.append(Word(w.start, w.end, w.word.strip()))
    return _finalise(words)


# --------------------------------------------------------------------------
# ASS output
# --------------------------------------------------------------------------

def group_words(words: list[Word], words_per_line: int = 3, max_chars: int = 22, max_gap: float = 0.7) -> list[list[Word]]:
    """Split words into short on-screen lines."""
    groups: list[list[Word]] = []
    current: list[Word] = []
    for word in words:
        if current:
            length = sum(len(w.text) + 1 for w in current) + len(word.text)
            gap = word.start - current[-1].end
            ends_sentence = current[-1].text[-1:] in ".?!,;:"
            if len(current) >= words_per_line or length > max_chars or gap > max_gap or ends_sentence:
                groups.append(current)
                current = []
        current.append(word)
    if current:
        groups.append(current)
    return groups


def ass_color(hex_color: str, alpha: int = 0) -> str:
    """'#RRGGBB' -> ASS '&HAABBGGRR'."""
    value = hex_color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"colour must look like #RRGGBB, got {hex_color!r}")
    r, g, b = value[0:2], value[2:4], value[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(
    words: list[Word],
    duration: float,
    style: CaptionStyle | None = None,
    title: str | None = None,
    width: int = 1080,
    height: int = 1920,
) -> str:
    """Build an ASS subtitle file: short lines, current word highlighted."""
    style = style or CaptionStyle()
    primary = ass_color(style.color)
    outline = ass_color(style.outline_color)
    back = ass_color(style.outline_color, alpha=0x80)
    margin = 60
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{style.font},{style.font_size},{primary},{primary},{outline},{back},-1,0,0,0,100,100,0,0,1,{style.outline},{style.shadow},5,{margin},{margin},0,1
Style: Title,{style.font},{style.title_font_size},{primary},{primary},{outline},{back},-1,0,0,0,100,100,0,0,1,{style.outline},{style.shadow},5,{margin},{margin},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    x = width // 2
    caption_y = int(height * style.position)
    title_y = int(height * style.title_position)
    highlight = ass_color(style.highlight_color)
    events = []

    if title:
        text = _escape(title.upper() if style.uppercase else title)
        events.append(
            f"Dialogue: 1,{format_ass_time(0)},{format_ass_time(duration)},Title,,0,0,0,,"
            f"{{\\an5\\pos({x},{title_y})\\q0}}{text}"
        )

    groups = group_words(words, style.words_per_line, style.max_chars)
    for g_index, group in enumerate(groups):
        group_end = group[-1].end
        if g_index + 1 < len(groups):
            next_start = groups[g_index + 1][0].start
            if next_start - group_end < 0.4:
                group_end = next_start  # avoid flicker between lines
        group_end = min(max(group_end, group[0].start + 0.3), duration)
        tokens = [_escape(w.text.upper() if style.uppercase else w.text) for w in group]
        for i, word in enumerate(group):
            start = group[0].start if i == 0 else word.start
            end = group[i + 1].start if i + 1 < len(group) else group_end
            if end <= start:
                continue
            parts = []
            for j, token in enumerate(tokens):
                if j == i:
                    parts.append(f"{{\\c{highlight}\\fscx108\\fscy108}}{token}{{\\c{primary}\\fscx100\\fscy100}}")
                else:
                    parts.append(token)
            events.append(
                f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},Caption,,0,0,0,,"
                f"{{\\an5\\pos({x},{caption_y})}}{' '.join(parts)}"
            )
    return header + "\n".join(events) + "\n"
