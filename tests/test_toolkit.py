import json
import shutil
import subprocess

import pytest

from tjr_clips.captions import (
    CaptionStyle, Word, ass_color, build_ass, group_words, load_words, parse_cues, parse_json3, words_for_clip,
)
from tjr_clips.cli import main, read_batch
from tjr_clips.render import video_filter
from tjr_clips.timecode import format_ass_time, parse_time

YOUTUBE_AUTO_VTT = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:03.000 align:start position:0%
so<00:00:01.400><c> the</c><00:00:01.700><c> market</c><00:00:02.200><c> swept</c>

00:00:03.000 --> 00:00:03.010 align:start position:0%
so the market swept


00:00:03.010 --> 00:00:05.000 align:start position:0%
so the market swept
the<00:00:03.500><c> lows</c><00:00:04.000><c> first</c>
"""

SRT = """1
00:00:10,000 --> 00:00:12,000
Wait for the

2
00:00:12,000 --> 00:00:14,000
<i>break of structure.</i>
"""


def test_parse_time():
    assert parse_time("83") == 83
    assert parse_time("1:23") == 83
    assert parse_time("01:02:03.5") == 3723.5
    assert parse_time("1h2m3s") == 3723
    assert parse_time("90s") == 90
    with pytest.raises(ValueError):
        parse_time("1:2:3:4")


def test_format_ass_time():
    assert format_ass_time(3723.456) == "1:02:03.46"
    assert format_ass_time(-1) == "0:00:00.00"


def test_youtube_auto_vtt_uses_inline_timings_without_duplicates():
    words = parse_cues(YOUTUBE_AUTO_VTT)
    assert [w.text for w in words] == ["so", "the", "market", "swept", "the", "lows", "first"]
    assert words[1].start == pytest.approx(1.4)
    assert words[5].start == pytest.approx(3.5)
    assert all(w.end > w.start for w in words)


def test_srt_spreads_words_and_strips_tags():
    words = parse_cues(SRT)
    assert [w.text for w in words] == ["Wait", "for", "the", "break", "of", "structure."]
    assert words[0].start == 10 and words[2].end == pytest.approx(12)
    assert words[3].start == 12


def test_json3_word_offsets():
    data = {"events": [
        {"tStartMs": 0, "dDurationMs": 5000},
        {"tStartMs": 1000, "dDurationMs": 2000, "segs": [
            {"utf8": "liquidity"}, {"utf8": " grab", "tOffsetMs": 600}, {"utf8": " [Music]", "tOffsetMs": 900}]},
        {"tStartMs": 2900, "aAppend": 1, "segs": [{"utf8": "\n"}]},
    ]}
    words = parse_json3(json.dumps(data))
    assert [w.text for w in words] == ["liquidity", "grab"]
    assert words[0].start == 1.0 and words[1].start == pytest.approx(1.6)


def test_words_for_clip_shifts_and_filters():
    words = [Word(1, 2, "a"), Word(10, 11, "b"), Word(14.6, 15.2, "c"), Word(20, 21, "d")]
    clipped = words_for_clip(words, 10, 15)
    assert [(w.text, w.start) for w in clipped] == [("b", 0), ("c", pytest.approx(4.6))]
    assert clipped[-1].end == pytest.approx(5)


def test_group_words_breaks_on_count_punctuation_and_gaps():
    words = [Word(i * 0.3, i * 0.3 + 0.25, t) for i, t in enumerate(["one", "two", "three", "four", "five."])]
    words.append(Word(5, 5.3, "six"))
    groups = group_words(words, words_per_line=3)
    assert [[w.text for w in g] for g in groups] == [["one", "two", "three"], ["four", "five."], ["six"]]


def test_build_ass_highlights_each_word():
    words = [Word(0, 0.5, "buy"), Word(0.5, 1.0, "the"), Word(1.0, 1.5, "dip")]
    ass = build_ass(words, 2.0, CaptionStyle(), title="Best {setup}")
    dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue")]
    assert len(dialogues) == 4  # title + one per word
    assert "BEST (SETUP)" in dialogues[0]
    highlight = ass_color("#FFD400")
    assert highlight == "&H0000D4FF"
    assert f"{{\\c{highlight}" in dialogues[1] and dialogues[1].index(highlight) < dialogues[1].index("BUY")
    assert dialogues[3].split(",")[2] == "0:00:01.50"  # last line ends with its last word


def test_video_filters_are_valid_names():
    for layout in ("blur", "crop", "fit"):
        assert video_filter(layout).endswith("[v]")
    with pytest.raises(ValueError):
        video_filter("square")


def test_read_batch(tmp_path):
    path = tmp_path / "clips.csv"
    path.write_text(
        "# comment line\nsource,start,end,name,title,layout,crop_x\n"
        "https://youtu.be/abc,1:00,1:30,first,Hook text,crop,0.3\n"
        "video.mp4,90,120,,,,\n"
    )
    jobs = read_batch(path)
    assert len(jobs) == 2
    assert jobs[0].start == 60 and jobs[0].layout == "crop" and jobs[0].crop_x == 0.3
    assert jobs[1].name is None and jobs[1].layout is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
@pytest.mark.parametrize("layout", ["blur", "crop", "fit"])
def test_end_to_end_render(tmp_path, layout):
    source = tmp_path / "talk.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
        "-c:v", "libx264", "-c:a", "aac", "-shortest", str(source),
    ], check=True)
    subs = tmp_path / "talk.srt"
    subs.write_text(SRT.replace("00:00:1", "00:00:0"))  # cues at 0-4s

    code = main([
        "make", str(source), "--start", "1", "--end", "5", "--name", f"test {layout}",
        "--subs", str(subs), "--layout", layout, "--title", "Test clip",
        "--out-dir", str(tmp_path / "out"), "--workdir", str(tmp_path / "work"), "--preset", "ultrafast",
    ])
    assert code == 0
    output = tmp_path / "out" / f"test-{layout}.mp4"
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
        "-of", "json", str(output),
    ], capture_output=True, text=True, check=True)
    info = json.loads(probe.stdout)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1080, 1920)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert float(info["format"]["duration"]) == pytest.approx(4, abs=0.15)
    assert load_words(subs)  # sanity: subtitle file parsed
