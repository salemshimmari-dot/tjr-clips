"""Cut, reframe to 9:16 and burn captions with ffmpeg."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

WIDTH, HEIGHT = 1080, 1920
LAYOUTS = ("blur", "crop", "fit")


def require_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("ffmpeg was not found on PATH. Install it (e.g. 'brew install ffmpeg').")
    return path


def video_filter(layout: str, crop_x: float = 0.5, zoom: float = 1.0) -> str:
    """ffmpeg filtergraph from input [0:v] to a 1080x1920 output labelled [v]."""
    if layout == "crop":
        # Cut a full-height 9:16 window out of the frame; crop_x picks where (0 left, 1 right).
        crop_x = min(max(crop_x, 0.0), 1.0)
        return (
            f"[0:v]crop=w='min(iw,ih*9/16)':h=ih:x='(iw-ow)*{crop_x:.4f}':y=0,"
            f"scale={WIDTH}:{HEIGHT},setsar=1[v]"
        )
    fg_width = int(WIDTH * zoom) // 2 * 2
    fg = f"scale={fg_width}:-2"
    if zoom > 1.0:
        fg += f",crop={WIDTH}:ih:(iw-{WIDTH})*{crop_x:.4f}:0"
    if layout == "fit":
        return (
            f"[0:v]{fg}[fg];color=c=black:s={WIDTH}x{HEIGHT}[bg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1[v]"
        )
    if layout == "blur":
        return (
            f"[0:v]split=2[a][b];"
            f"[a]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},"
            f"boxblur=25:3,eq=brightness=-0.12[bg];"
            f"[b]{fg}[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
    raise ValueError(f"unknown layout {layout!r}; choose from {', '.join(LAYOUTS)}")


def _filter_path(path: Path) -> str:
    """Escape a path for use inside an ffmpeg filter argument."""
    text = str(path.resolve()).replace("\\", "/")
    return text.replace(":", r"\:").replace("'", r"\'").replace(",", r"\,").replace("[", r"\[").replace("]", r"\]")


def render(
    source: Path,
    output: Path,
    start: float,
    end: float,
    *,
    layout: str = "blur",
    crop_x: float = 0.5,
    zoom: float = 1.0,
    ass_file: Path | None = None,
    crf: int = 20,
    preset: str = "medium",
    fps: int | None = None,
    verbose: bool = False,
) -> Path:
    """Render source[start:end] (seconds within the file) as a vertical clip."""
    ffmpeg = require_ffmpeg()
    output.parent.mkdir(parents=True, exist_ok=True)
    graph = video_filter(layout, crop_x, zoom)
    if fps:
        graph = graph[: -len("[v]")] + f",fps={fps}[v]"
    if ass_file:
        graph = graph[: -len("[v]")] + f",ass='{_filter_path(ass_file)}'[v]"
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "info" if verbose else "error",
        "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(source),
        "-filter_complex", graph,
        "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-movflags", "+faststart",
        str(output),
    ]
    subprocess.run(cmd, check=True)
    return output


def extract_audio(source: Path, output: Path, start: float, end: float) -> Path:
    """Write a 16 kHz mono WAV of source[start:end] for transcription."""
    ffmpeg = require_ffmpeg()
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(source),
        "-vn", "-ac", "1", "-ar", "16000", str(output),
    ]
    subprocess.run(cmd, check=True)
    return output
