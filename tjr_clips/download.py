"""Fetch video sections and captions with yt-dlp."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Fetched:
    video: Path
    # Source-video time at which the downloaded file starts.
    offset: float
    video_id: str
    title: str
    subtitles: Path | None = None


def is_url(source: str) -> bool:
    return bool(re.match(r"^https?://", source.strip(), re.I))


def _base_opts(cookies_from_browser: str | None, cookies_file: str | None) -> dict:
    opts: dict = {"quiet": True, "no_warnings": True, "noprogress": True}
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    if cookies_file:
        opts["cookiefile"] = cookies_file
    return opts


def fetch_section(
    url: str,
    start: float,
    end: float,
    workdir: Path,
    *,
    pad: float = 3.0,
    max_height: int = 1080,
    with_subtitles: bool = True,
    sub_langs: tuple[str, ...] = ("en", "en-US", "en-orig", "en.*"),
    cookies_from_browser: str | None = None,
    cookies_file: str | None = None,
) -> Fetched:
    """Download [start - pad, end + pad] of a video, plus its captions if available."""
    import yt_dlp
    from yt_dlp.utils import download_range_func

    workdir.mkdir(parents=True, exist_ok=True)
    base = _base_opts(cookies_from_browser, cookies_file)

    with yt_dlp.YoutubeDL(base) as ydl:
        info = ydl.extract_info(url, download=False)
    video_id = info.get("id", "video")
    title = info.get("title", video_id)
    duration = info.get("duration") or 0

    dl_start = max(0.0, start - pad)
    dl_end = end + pad
    if duration:
        dl_end = min(dl_end, float(duration))

    stem = f"{video_id}_{int(dl_start * 1000)}_{int(dl_end * 1000)}"
    existing = sorted(p for p in workdir.glob(f"{stem}.*") if p.suffix in {".mp4", ".mkv", ".webm"})
    if existing:
        video_path = existing[0]
    else:
        opts = dict(base)
        opts.update(
            {
                "format": (
                    f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/"
                    f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b"
                ),
                "merge_output_format": "mp4",
                "outtmpl": str(workdir / f"{stem}.%(ext)s"),
                "download_ranges": download_range_func(None, [(dl_start, dl_end)]),
                "force_keyframes_at_cuts": True,
            }
        )
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        candidates = sorted(p for p in workdir.glob(f"{stem}.*") if p.suffix in {".mp4", ".mkv", ".webm"})
        if not candidates:
            raise RuntimeError(f"yt-dlp did not produce a video file for {url}")
        video_path = candidates[0]

    subs = None
    if with_subtitles:
        subs = fetch_subtitles(url, video_id, workdir, sub_langs, base)

    return Fetched(video=video_path, offset=dl_start, video_id=video_id, title=title, subtitles=subs)


def fetch_subtitles(url: str, video_id: str, workdir: Path, langs: tuple[str, ...], base: dict) -> Path | None:
    """Download manual or auto captions (json3 preferred: it has word timings)."""
    import yt_dlp

    existing = _find_subs(workdir, video_id)
    if existing:
        return existing
    opts = dict(base)
    opts.update(
        {
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": list(langs),
            "subtitlesformat": "json3/vtt/srt/best",
            "outtmpl": str(workdir / f"{video_id}.subs.%(ext)s"),
        }
    )
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:  # captions are optional; carry on without them
        print(f"  ! could not download captions: {exc}")
        return None
    return _find_subs(workdir, video_id)


def _find_subs(workdir: Path, video_id: str) -> Path | None:
    files = [p for p in workdir.glob(f"{video_id}.subs.*") if p.suffix in {".json3", ".vtt", ".srt"}]
    if not files:
        return None
    # Prefer human-made English, then json3 (word timings), then anything.
    def rank(p: Path) -> tuple:
        name = p.name
        return ("-orig" in name, {".json3": 0, ".vtt": 1, ".srt": 2}[p.suffix], name)
    return sorted(files, key=rank)[0]
