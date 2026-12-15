# tjr-clips

Turn YouTube videos (or local recordings) into vertical **9:16 clips** with
big, burned-in captions that highlight each word as it's spoken.

- Downloads **only the part you need** with [yt-dlp](https://github.com/yt-dlp/yt-dlp), so it works on multi-hour streams.
- Captions come from YouTube's own captions (with per-word timing), or from
  [Whisper](https://github.com/SYSTRAN/faster-whisper) if a video has none, or from your own `.srt`/`.vtt` file.
- Three framings: `blur` (whole video over a blurred fill, best for charts), `crop` (full-height cut), `fit` (black bars).
- Output: 1080×1920 H.264/AAC MP4, ready for Shorts, TikTok and Reels.

## Install

Needs Python 3.9+ and [ffmpeg](https://ffmpeg.org/) (`brew install ffmpeg`, `winget install ffmpeg`, or `apt install ffmpeg`).

```bash
git clone https://github.com/salemshimmari-dot/tjr-clips.git
cd tjr-clips
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e .              # add '[whisper]' for transcription: pip install -e '.[whisper]'
```

Keep yt-dlp current, since YouTube changes often: `pip install -U yt-dlp`.

## Make one clip

```bash
tjr-clips make "https://www.youtube.com/watch?v=VIDEO_ID" --start 12:30 --end 13:15 --title "How I trade the open"
```

The clip lands in `clips/`. Useful options:

| Option | What it does |
| --- | --- |
| `--layout blur\|crop\|fit` | Framing (default `blur`). |
| `--crop-x 0.3` | Where to aim the `crop` window (0 = left, 1 = right). |
| `--zoom 1.5` | In `blur`/`fit`, enlarge the video and trim the sides (good for small chart text). |
| `--captions auto\|youtube\|whisper\|file\|none` | Caption source (default `auto`: YouTube, then Whisper). |
| `--subs file.srt` | Your own captions, timed to the full source video. |
| `--title "..."` | Text pinned at the top for the whole clip. |
| `--words-per-line 3`, `--font-size 84`, `--font Arial` | Caption look. |
| `--highlight "#FFD400"`, `--color "#FFFFFF"` | Caption colours. |
| `--caption-y 0.72` | Caption height on screen (0 = top, 1 = bottom). |
| `--no-uppercase` | Keep original letter case. |
| `--cookies-from-browser chrome` | Use your YouTube login if YouTube asks you to sign in. |

A local file works the same way: `tjr-clips make stream.mp4 -s 1:02:10 -e 1:03:00`.

## Make many clips

List them in a CSV (see [`clips.example.csv`](clips.example.csv)) and run:

```bash
tjr-clips batch clips.csv
```

Columns: `source,start,end` plus optional `name,title,layout,crop_x,zoom,subs`. Empty cells use
the command-line defaults, so `tjr-clips batch clips.csv --layout crop` changes every row without one.

## Notes

- **"Sign in to confirm you're not a bot"**: add `--cookies-from-browser chrome` (or `firefox`, `safari`, ...).
- **Whisper** downloads its model the first time (`small` ≈ 500 MB). Use `--whisper-model base` for speed or
  `large-v3` for accuracy.
- Downloads and caption files are cached in `.cache/`, so re-rendering a clip with a different style is quick.
- Only clip videos you have the rights to use.

## Development

```bash
pip install -e '.[dev]'
pytest
```
