import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from yt_dlp import YoutubeDL
from yt_dlp.utils import YoutubeDLError, match_filter_func, sanitize_filename

from app.guard import BadLink

MAX_TOTAL_BYTES = 2 * 1024**3
MAX_PLAYLIST_ITEMS = 25
UNFINISHED_SUFFIXES = {".part", ".ytdl", ".temp"}
COLLECTION_TYPES = {"playlist", "multi_video"}
NO_MEDIA_MESSAGE = "We couldn't get a video from that link"

Kind = Literal["video", "audio"]


class TooLarge(Exception):
    pass


class _SilentLogger:
    def debug(self, message: str) -> None:
        pass

    info = warning = error = debug


@dataclass
class MediaInfo:
    title: str
    site: str
    thumbnail: str | None
    is_playlist: bool
    count: int
    heights: list[int]


def _too_large() -> TooLarge:
    return TooLarge(f"The download is over the {MAX_TOTAL_BYTES // 1024**3} GB limit")


def _base_opts() -> dict:
    # ponytail: dropping the generic extractor blocks redirect-to-internal SSRF; an egress firewall covers the rest
    return {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        "allowed_extractors": ["default", "-generic"],
        "noplaylist": True,
        "playlistend": MAX_PLAYLIST_ITEMS,
    }


def _opts(kind: Kind, height: int | None, workdir: Path) -> dict:
    # 1) Set the limits and output location every download shares
    opts = _base_opts() | {
        "ignoreerrors": "only_download",
        "match_filter": match_filter_func("!is_live"),
        "paths": {"home": str(workdir)},
        "outtmpl": "%(title).80B [%(id)s].%(ext)s",
    }

    # 2) Pick audio-only MP3 or capped-height MP4 that common players can open
    if kind == "audio":
        opts["format"] = "ba/b"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]
    else:
        cap = f"[height<={height}]" if height else ""
        opts["format"] = f"bv*{cap}+ba/b{cap}"
        opts["format_sort"] = ["vcodec:h264", "acodec:aac"]
        opts["merge_output_format"] = "mp4"
        opts["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]
    return opts


def _extract(opts: dict, url: str, download: bool) -> dict | None:
    try:
        with YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=download)
    except YoutubeDLError:
        raise BadLink(NO_MEDIA_MESSAGE)


def _disk_usage(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.iterdir() if p.is_file())


def probe(url: str) -> MediaInfo:
    # 1) Read metadata without downloading, listing playlists shallowly
    info = _extract(_base_opts() | {"extract_flat": "in_playlist"}, url, download=False)
    if not info:
        raise BadLink(NO_MEDIA_MESSAGE)

    # 2) Map it to the shape the page needs
    is_playlist = info.get("_type") in COLLECTION_TYPES
    heights = {f["height"] for f in info.get("formats") or [] if f.get("height") and f.get("vcodec") != "none"}
    return MediaInfo(
        title=info.get("title") or "Untitled",
        site=info.get("extractor_key") or info.get("extractor") or "Unknown",
        thumbnail=info.get("thumbnail"),
        is_playlist=is_playlist,
        count=(info.get("playlist_count") or len(list(info.get("entries") or []))) if is_playlist else 1,
        heights=sorted(heights, reverse=True),
    )


def fetch(url: str, kind: Kind, height: int | None, workdir: Path) -> Path:
    # 1) Watch the size of everything this job writes
    tripped = []

    def watchdog(update: dict) -> None:
        expected = update.get("total_bytes") or update.get("total_bytes_estimate") or 0
        if max(expected, _disk_usage(workdir)) > MAX_TOTAL_BYTES:
            tripped.append(True)
            raise _too_large()

    # 2) Download, reporting the size limit however yt-dlp surfaced it
    opts = _opts(kind, height, workdir) | {"progress_hooks": [watchdog]}
    try:
        info = _extract(opts, url, download=True)
    except BadLink:
        if tripped:
            raise _too_large()
        raise
    if tripped:
        raise _too_large()

    # 3) Keep only finished files
    files = sorted(p for p in workdir.iterdir() if p.is_file() and p.suffix not in UNFINISHED_SUFFIXES)
    if not files:
        raise BadLink(NO_MEDIA_MESSAGE)

    # 4) Hand back the single file, or zip a collection and drop the originals
    if (info or {}).get("_type") not in COLLECTION_TYPES:
        return files[0]
    archive = workdir / f"{sanitize_filename(info.get('title') or 'playlist')}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        for file in files:
            zf.write(file, file.name)
            file.unlink()
    return archive
