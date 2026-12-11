"""Musiqa qidiruvchi bot uchun yordamchi media funksiyalari."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
from pathlib import Path

import imageio_ffmpeg
from shazamio import Shazam

logger = logging.getLogger("musicbot.media")


def ensure_ffmpeg() -> Path:
    """imageio-ffmpeg ichidagi ffmpeg'ni bin/ffmpeg.exe ga nusxalaydi."""
    from config import BIN_DIR

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target = BIN_DIR / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if target.exists() and target.stat().st_size > 0:
        return target

    source = Path(imageio_ffmpeg.get_ffmpeg_exe())
    tmp = target.with_suffix(".tmp")
    shutil.copy2(source, tmp)
    tmp.replace(target)
    try:
        target.chmod(0o755)
    except OSError:
        pass
    return target


FFMPEG = ensure_ffmpeg()
FFMPEG_DIR = FFMPEG.parent
os.environ["PATH"] = str(FFMPEG_DIR) + os.pathsep + os.environ.get("PATH", "")


async def run_process(
    cmd: list[str], timeout: int = 180, cwd: Path | None = None
) -> tuple[int, str]:
    creationflags = 0
    if sys.platform == "win32":
        import subprocess

        creationflags = subprocess.CREATE_NO_WINDOW

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        cwd=str(cwd) if cwd else None,
        creationflags=creationflags,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return -1, "timeout"

    text = (stdout or b"").decode("utf-8", errors="replace")
    return proc.returncode or 0, text


async def extract_audio(source: Path, target: Path, seconds: int = 60) -> bool:
    cmd = [
        str(FFMPEG),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "44100",
        "-t",
        str(seconds),
        str(target),
    ]
    code, output = await run_process(cmd, timeout=90)
    if code != 0 or not target.exists():
        logger.warning("Audio ajratib bo'lmadi: %s", output[-400:])
        return False
    return True


async def recognize(path: Path) -> dict | None:
    shazam = Shazam()
    try:
        result = await shazam.recognize(str(path))
    except Exception:
        logger.exception("Shazam xatosi")
        return None
    finally:
        close = getattr(shazam, "close", None)
        if close:
            try:
                await close()
            except Exception:
                pass

    track = (result or {}).get("track")
    if not track:
        return None
    return track


async def download_media(
    url: str, target_dir: Path, timeout: int = 240, search: bool = False
) -> Path | None:
    from config import MAX_DOWNLOAD_MB

    target_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(target_dir / "media.%(ext)s")

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--no-warnings",
        "--no-progress",
        "--newline",
        "--socket-timeout",
        "25",
        "--retries",
        "2",
        "--max-filesize",
        f"{MAX_DOWNLOAD_MB}M",
        "--merge-output-format",
        "mp4",
        "--ffmpeg-location",
        str(FFMPEG_DIR),
        "-f",
        "bv*[height<=480]+ba/b[height<=480]/b",
        "-S",
        "vcodec:h264,acodec:aac,res:480",
        "--match-filter",
        "duration < 1200",
        "-o",
        output_template,
    ]
    if search:
        cmd.append(f"ytsearch1:{url}")
    else:
        cmd.append(url)

    code, output = await run_process(cmd, timeout=timeout)
    if code != 0:
        logger.warning("yt-dlp xato (%s): %s", code, output[-500:])
        return None

    files = [
        item
        for item in target_dir.iterdir()
        if item.is_file() and item.suffix.lower() != ".part"
    ]
    if not files:
        return None

    media = max(files, key=lambda item: item.stat().st_size)
    return media


def preview_audio_url(track: dict) -> str | None:
    hub = track.get("hub") or {}
    for action in hub.get("actions") or []:
        if action.get("type") != "uri":
            continue
        uri = (action.get("uri") or "").strip()
        if uri.startswith("http") and (".m4a" in uri or ".mp3" in uri or "audio" in uri):
            return uri
    return None


def cover_url(track: dict) -> str | None:
    images = track.get("images") or {}
    for key in ("coverarthq", "coverart", "background"):
        value = images.get(key)
        if value:
            return value
    return None


def shazam_link(track: dict) -> str | None:
    return ((track.get("share") or {}).get("href")) or None


def split_artist(title: str, subtitle: str) -> tuple[str, str]:
    return (title or "").strip(), (subtitle or "").strip()


async def close_quietly(path: Path) -> None:
    try:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists():
            os.remove(path)
    except OSError:
        pass
