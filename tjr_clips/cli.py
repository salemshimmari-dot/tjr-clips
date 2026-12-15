"""Command-line interface: `tjr-clips make ...` and `tjr-clips batch ...`."""

from __future__ import annotations

import argparse
import csv
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .captions import CaptionStyle, build_ass, load_words, transcribe, words_for_clip
from .download import fetch_section, is_url
from .render import LAYOUTS, extract_audio, render
from .timecode import format_label, parse_time

CAPTION_MODES = ("auto", "youtube", "whisper", "file", "none")


@dataclass
class ClipJob:
    source: str
    start: float
    end: float
    name: str | None = None
    title: str | None = None
    layout: str | None = None
    crop_x: float | None = None
    zoom: float | None = None
    subs: str | None = None


def slugify(text: str, limit: int = 60) -> str:
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[\s_-]+", "-", text)[:limit].strip("-") or "clip"


def make_clip(job: ClipJob, args: argparse.Namespace) -> Path:
    if job.end <= job.start:
        raise ValueError(f"end ({job.end}s) must be after start ({job.start}s)")
    layout = job.layout or args.layout
    crop_x = job.crop_x if job.crop_x is not None else args.crop_x
    zoom = job.zoom if job.zoom is not None else args.zoom
    subs_path = job.subs or args.subs
    mode = args.captions
    if subs_path and mode == "auto":
        mode = "file"
    if mode == "file" and not subs_path:
        raise ValueError("--captions file needs --subs PATH")

    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    # 1. Get the video (a padded section for URLs, the file itself otherwise).
    if is_url(job.source):
        print(f"→ downloading {format_label(job.start)}–{format_label(job.end)} of {job.source}")
        fetched = fetch_section(
            job.source, job.start, job.end, workdir,
            max_height=args.max_height,
            with_subtitles=mode in ("auto", "youtube"),
            cookies_from_browser=args.cookies_from_browser,
            cookies_file=args.cookies,
        )
        video, offset, base_name = fetched.video, fetched.offset, fetched.title
        youtube_subs = fetched.subtitles
    else:
        video = Path(job.source).expanduser()
        if not video.exists():
            raise FileNotFoundError(video)
        offset, base_name, youtube_subs = 0.0, video.stem, None

    local_start, local_end = job.start - offset, job.end - offset
    duration = job.end - job.start

    # 2. Captions → word timings relative to the clip.
    words = None
    if mode == "file":
        words = words_for_clip(load_words(subs_path), job.start, job.end)
    elif mode in ("auto", "youtube") and youtube_subs:
        print(f"→ using captions from {youtube_subs.name}")
        words = words_for_clip(load_words(youtube_subs), job.start, job.end)
    elif mode == "youtube":
        print("  ! no YouTube captions found; clip will have none")
    if words is None and mode in ("auto", "whisper"):
        try:
            print(f"→ transcribing with Whisper ({args.whisper_model})")
            with tempfile.TemporaryDirectory() as tmp:
                wav = extract_audio(video, Path(tmp) / "audio.wav", local_start, local_end)
                words = transcribe(wav, args.whisper_model, args.language)
        except RuntimeError as exc:
            if mode == "whisper":
                raise
            print(f"  ! {exc}\n  ! clip will have no captions")
    if words is not None and not words:
        print("  ! no speech found in the captions for this range")

    # 3. Write the ASS file and render.
    name = job.name or f"{slugify(base_name)}_{format_label(job.start)}-{format_label(job.end)}"
    output = Path(args.out_dir) / f"{slugify(name, 80)}.mp4"
    style = CaptionStyle(
        font=args.font,
        font_size=args.font_size,
        color=args.color,
        highlight_color=args.highlight,
        uppercase=not args.no_uppercase,
        words_per_line=args.words_per_line,
        position=args.caption_y,
    )
    title = job.title if job.title is not None else args.title
    ass_file = None
    if words or title:
        ass_file = workdir / f"{output.stem}.ass"
        ass_file.write_text(build_ass(words or [], duration, style, title=title or None), encoding="utf-8")

    print(f"→ rendering {output} ({layout}, {duration:.1f}s)")
    render(
        video, output, local_start, local_end,
        layout=layout, crop_x=crop_x, zoom=zoom, ass_file=ass_file,
        crf=args.crf, preset=args.preset, fps=args.fps, verbose=args.verbose,
    )
    print(f"✓ {output}")
    return output


def read_batch(path: Path) -> list[ClipJob]:
    """Read clips from CSV with columns: source,start,end[,name,title,layout,crop_x,zoom,subs]."""
    jobs = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = (line for line in handle if line.strip() and not line.lstrip().startswith("#"))
        for row in csv.DictReader(rows):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("source"):
                continue
            jobs.append(
                ClipJob(
                    source=row["source"],
                    start=parse_time(row["start"]),
                    end=parse_time(row["end"]),
                    name=row.get("name") or None,
                    title=row.get("title") or None,
                    layout=row.get("layout") or None,
                    crop_x=float(row["crop_x"]) if row.get("crop_x") else None,
                    zoom=float(row["zoom"]) if row.get("zoom") else None,
                    subs=row.get("subs") or None,
                )
            )
    return jobs


def _add_common(parser: argparse.ArgumentParser) -> None:
    out = parser.add_argument_group("output")
    out.add_argument("--out-dir", default="clips", help="where finished clips go (default: clips/)")
    out.add_argument("--workdir", default=".cache", help="downloads and caption files (default: .cache/)")
    out.add_argument("--layout", choices=LAYOUTS, default="blur",
                     help="blur: whole video over a blurred fill (default); crop: full-height 9:16 cut; fit: black bars")
    out.add_argument("--crop-x", type=float, default=0.5,
                     help="horizontal focus for crop/zoom, 0=left 0.5=centre 1=right")
    out.add_argument("--zoom", type=float, default=1.0,
                     help="blur/fit only: enlarge the video (e.g. 1.4) and crop the sides")
    out.add_argument("--crf", type=int, default=20, help="x264 quality, lower is better (default 20)")
    out.add_argument("--preset", default="medium", help="x264 preset (default medium)")
    out.add_argument("--fps", type=int, help="force a frame rate, e.g. 30")
    out.add_argument("--max-height", type=int, default=1080, help="highest source resolution to download")

    cap = parser.add_argument_group("captions")
    cap.add_argument("--captions", choices=CAPTION_MODES, default="auto",
                     help="auto: YouTube captions, else Whisper (default); file: use --subs")
    cap.add_argument("--subs", help="subtitle file (.json3/.vtt/.srt) timed to the source video")
    cap.add_argument("--whisper-model", default="small", help="faster-whisper model (tiny/base/small/medium/large-v3)")
    cap.add_argument("--language", default="en", help="spoken language for Whisper")
    cap.add_argument("--title", help="text pinned at the top for the whole clip")
    cap.add_argument("--font", default="Arial", help="caption font (default Arial)")
    cap.add_argument("--font-size", type=int, default=84)
    cap.add_argument("--color", default="#FFFFFF", help="caption colour")
    cap.add_argument("--highlight", default="#FFD400", help="colour of the word being spoken")
    cap.add_argument("--words-per-line", type=int, default=3)
    cap.add_argument("--caption-y", type=float, default=0.72,
                     help="caption height as a fraction of the frame, 0=top 1=bottom (default 0.72)")
    cap.add_argument("--no-uppercase", action="store_true", help="keep original letter case")

    net = parser.add_argument_group("YouTube access")
    net.add_argument("--cookies-from-browser", metavar="BROWSER",
                     help="use your browser's YouTube login, e.g. chrome, firefox, safari")
    net.add_argument("--cookies", metavar="FILE", help="Netscape cookies.txt file")

    parser.add_argument("-v", "--verbose", action="store_true", help="show ffmpeg output")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tjr-clips", description="Turn YouTube videos into vertical 9:16 clips with captions."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    make = sub.add_parser("make", help="make one clip")
    make.add_argument("source", help="YouTube URL or local video file")
    make.add_argument("--start", "-s", required=True, help="e.g. 12:34 or 1:02:03.5")
    make.add_argument("--end", "-e", required=True, help="e.g. 13:20")
    make.add_argument("--name", "-n", help="output file name (without .mp4)")
    _add_common(make)

    batch = sub.add_parser("batch", help="make every clip listed in a CSV file")
    batch.add_argument("csv", type=Path, help="CSV with columns source,start,end[,name,title,layout,crop_x,zoom,subs]")
    _add_common(batch)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "make":
            jobs = [ClipJob(args.source, parse_time(args.start), parse_time(args.end), name=args.name)]
        else:
            jobs = read_batch(args.csv)
            if not jobs:
                print(f"no clips found in {args.csv}", file=sys.stderr)
                return 1
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    failed = 0
    for index, job in enumerate(jobs, 1):
        if len(jobs) > 1:
            print(f"\n[{index}/{len(jobs)}] {job.name or job.source}")
        try:
            make_clip(job, args)
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # keep going through a batch
            failed += 1
            print(f"✗ failed: {exc}", file=sys.stderr)
    if len(jobs) > 1:
        print(f"\nDone: {len(jobs) - failed} made, {failed} failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
