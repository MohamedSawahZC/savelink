import zipfile
from pathlib import Path

import pytest
from yt_dlp.utils import DownloadError

from app import media
from app.guard import BadLink
from app.media import MediaInfo, TooLarge, _opts, fetch, probe

VIDEO_INFO = {
    "title": "Cat video",
    "extractor_key": "Youtube",
    "thumbnail": "https://i.ytimg.com/cat.jpg",
    "formats": [
        {"height": 720, "vcodec": "avc1"},
        {"height": 1080, "vcodec": "vp9"},
        {"height": None, "vcodec": "none"},
        {"height": 720, "vcodec": "vp9"},
        {"height": 90, "vcodec": "none", "format_note": "storyboard"},
        {},
    ],
}


def fake_ydl(info=None, error=None, writes=(), progress=(), seen=None):
    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts
            if seen is not None:
                seen.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            if error:
                raise error
            if download:
                folder = Path(self.opts["paths"]["home"])
                for name in writes:
                    (folder / name).write_bytes(b"data")
                for update in progress:
                    for hook in self.opts.get("progress_hooks", []):
                        hook(update)
            return info

    return FakeYDL


def test_probe_maps_single_video(monkeypatch):
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(VIDEO_INFO))

    info = probe("https://youtube.com/watch?v=1")

    assert info == MediaInfo(
        title="Cat video",
        site="Youtube",
        thumbnail="https://i.ytimg.com/cat.jpg",
        is_playlist=False,
        count=1,
        heights=[1080, 720],
    )


def test_probe_maps_playlist_using_reported_count(monkeypatch):
    playlist = {"_type": "playlist", "title": "Mix", "extractor_key": "TikTok", "entries": [{}, {}], "playlist_count": 140}
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(playlist))

    info = probe("https://tiktok.com/@x")

    assert info.is_playlist is True
    assert info.count == 140
    assert info.heights == []


def test_probe_treats_multi_video_posts_as_playlists(monkeypatch):
    post = {"_type": "multi_video", "title": "Post", "extractor_key": "Twitter", "entries": [{}, {}, {}]}
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(post))

    info = probe("https://x.com/a/status/1")

    assert info.is_playlist is True
    assert info.count == 3


def test_probe_uses_safe_shallow_options(monkeypatch):
    seen = []
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(VIDEO_INFO, seen=seen))

    probe("https://youtube.com/watch?v=1&list=RD1")

    assert "-generic" in seen[0]["allowed_extractors"]
    assert seen[0]["noplaylist"] is True
    assert seen[0]["playlistend"] == 25


def test_probe_turns_extractor_errors_into_bad_link_without_leaking_details(monkeypatch):
    error = DownloadError("ERROR: [generic] http://10.0.0.5/admin: secret internal page")
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(error=error))

    with pytest.raises(BadLink) as caught:
        probe("https://example.com/nothing")

    assert "10.0.0.5" not in str(caught.value)


def test_audio_options_extract_mp3(tmp_path):
    opts = _opts("audio", None, tmp_path)

    assert opts["postprocessors"][0]["key"] == "FFmpegExtractAudio"
    assert opts["postprocessors"][0]["preferredcodec"] == "mp3"


def test_video_options_cap_height_and_prefer_widely_playable_mp4(tmp_path):
    opts = _opts("video", 720, tmp_path)

    assert "height<=720" in opts["format"]
    assert opts["merge_output_format"] == "mp4"
    assert opts["format_sort"][:2] == ["vcodec:h264", "acodec:aac"]
    assert {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"} in opts["postprocessors"]


def test_options_always_enforce_safety_limits(tmp_path):
    opts = _opts("video", None, tmp_path)

    assert opts["playlistend"] == 25
    assert opts["noplaylist"] is True
    assert opts["noprogress"] is True
    assert opts["ignoreerrors"] == "only_download"
    assert "-generic" in opts["allowed_extractors"]
    assert opts["paths"]["home"] == str(tmp_path)


def test_options_reject_live_streams(tmp_path):
    match = _opts("video", None, tmp_path)["match_filter"]

    assert match({"is_live": True})
    assert match({"is_live": False}) is None


def test_options_silence_yt_dlp_output(tmp_path):
    logger = _opts("video", None, tmp_path)["logger"]

    for level in ("debug", "info", "warning", "error"):
        assert getattr(logger, level)("https://private.example/watch") is None


def test_fetch_returns_single_file(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(VIDEO_INFO, writes=["cat.mp4"]))

    path = fetch("https://youtube.com/watch?v=1", "video", None, tmp_path)

    assert path.name == "cat.mp4"


def test_fetch_zips_playlist_and_removes_originals(monkeypatch, tmp_path):
    playlist = {"_type": "playlist", "title": "My Mix", "entries": []}
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(playlist, writes=["a.mp3", "b.mp3", "c.mp3.part"]))

    # 1) Download a playlist as audio
    path = fetch("https://youtube.com/playlist?list=1", "audio", None, tmp_path)

    # 2) Only finished files end up in the zip, and only the zip stays on disk
    assert path.name == "My Mix.zip"
    with zipfile.ZipFile(path) as archive:
        assert sorted(archive.namelist()) == ["a.mp3", "b.mp3"]
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix != ".part") == ["My Mix.zip"]


def test_fetch_zips_multi_video_posts(monkeypatch, tmp_path):
    post = {"_type": "multi_video", "title": "Post", "entries": []}
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(post, writes=["1.mp4", "2.mp4"]))

    path = fetch("https://x.com/a/status/1", "video", None, tmp_path)

    assert path.suffix == ".zip"


def test_fetch_stops_when_expected_size_passes_the_cap(monkeypatch, tmp_path):
    big = {"status": "downloading", "total_bytes": media.MAX_TOTAL_BYTES + 1, "downloaded_bytes": 10}
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(VIDEO_INFO, progress=[big]))

    with pytest.raises(TooLarge):
        fetch("https://youtube.com/watch?v=1", "video", None, tmp_path)


def test_fetch_stops_when_disk_usage_passes_the_cap(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "MAX_TOTAL_BYTES", 6)
    unknown_size = {"status": "downloading", "downloaded_bytes": 4}
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(VIDEO_INFO, writes=["a.part", "b.part"], progress=[unknown_size]))

    with pytest.raises(TooLarge):
        fetch("https://youtube.com/watch?v=1", "video", None, tmp_path)


def test_fetch_reports_bad_link_when_nothing_was_saved(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(VIDEO_INFO, writes=[]))

    with pytest.raises(BadLink):
        fetch("https://youtube.com/watch?v=1", "video", None, tmp_path)


def test_fetch_turns_download_errors_into_bad_link(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "YoutubeDL", fake_ydl(error=DownloadError("Private video")))

    with pytest.raises(BadLink):
        fetch("https://youtube.com/watch?v=1", "video", None, tmp_path)
