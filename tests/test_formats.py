import pytest

from cartel_grabber.config import Settings
from cartel_grabber.formats import (
    UnknownQuality,
    build_format_selector,
    build_postprocessors,
    build_ydl_opts,
    is_audio_only,
    normalize_quality,
    _parse_rate,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1080p", "1080p"),
        ("1080", "1080p"),
        ("  720P ", "720p"),
        ("best", "best"),
        ("mp3", "audio-mp3"),
        ("audio-flac", "audio-flac"),
        (None, "1080p"),
        ("", "1080p"),
    ],
)
def test_normalize_quality(raw, expected):
    assert normalize_quality(raw) == expected


def test_normalize_quality_rejects_garbage():
    with pytest.raises(UnknownQuality):
        normalize_quality("4k-ultra-mega")


def test_video_selector_caps_height_and_has_fallbacks():
    selector = build_format_selector("720p")
    assert "[height<=720]" in selector
    # последним вариантом всегда идёт «хоть что-нибудь»
    assert selector.split("/")[-1] == "best"


def test_best_selector_has_no_height_cap():
    assert "height<=" not in build_format_selector("best")


def test_audio_selector_ignores_video():
    assert build_format_selector("audio-mp3") == "bestaudio/best"
    assert is_audio_only("audio-mp3")
    assert not is_audio_only("1080p")


def test_audio_postprocessor_matches_preset():
    pps = build_postprocessors("audio-mp3", Settings())
    extract = next(p for p in pps if p["key"] == "FFmpegExtractAudio")
    assert extract["preferredcodec"] == "mp3"
    assert extract["preferredquality"] == "320"


def test_lossless_audio_has_no_bitrate():
    pps = build_postprocessors("audio-flac", Settings())
    extract = next(p for p in pps if p["key"] == "FFmpegExtractAudio")
    assert "preferredquality" not in extract


def test_thumbnail_requires_download(tmp_path):
    settings = Settings(output_dir=str(tmp_path), embed_thumbnail=True)
    opts = build_ydl_opts("720p", settings)
    assert opts["writethumbnail"] is True
    assert opts["merge_output_format"] == "mp4"


def test_audio_opts_have_no_merge_format(tmp_path):
    settings = Settings(output_dir=str(tmp_path))
    opts = build_ydl_opts("audio-mp3", settings)
    assert "merge_output_format" not in opts


def test_playlist_opts_use_playlist_template(tmp_path):
    settings = Settings(output_dir=str(tmp_path))
    single = build_ydl_opts("720p", settings, is_playlist=False)["outtmpl"]["default"]
    multi = build_ydl_opts("720p", settings, is_playlist=True)["outtmpl"]["default"]
    assert single != multi
    assert "playlist_index" in multi


def test_subtitle_langs_are_split(tmp_path):
    settings = Settings(output_dir=str(tmp_path), write_subs=True, sub_langs="ru, en ,de")
    opts = build_ydl_opts("720p", settings)
    assert opts["subtitleslangs"] == ["ru", "en", "de"]


@pytest.mark.parametrize(
    "raw,expected",
    [("2M", 2 * 1024**2), ("500K", 500 * 1024), ("1024", 1024), ("1.5M", int(1.5 * 1024**2)),
     ("", None), ("мусор", None)],
)
def test_parse_rate(raw, expected):
    assert _parse_rate(raw) == expected
