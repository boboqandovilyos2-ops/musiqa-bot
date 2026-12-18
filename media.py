"""Media yuklash, aniqlash va siqish yordamchilari."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
from dataclasses import dataclass, field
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


@dataclass
class DownloadResult:
    path: Path
    title: str = ""
    uploader: str = ""
    duration: int = 0
    webpage_url: str = ""
    thumbnail: str = ""
    width: int = 0
    height: int = 0
    info: dict = field(default_factory=dict)


@dataclass
class ProbeResult:
    """To'liq yuklamasdan olingan metadata + to'g'ridan-to'g'ri havola."""

    direct_url: str
    title: str = ""
    uploader: str = ""
    duration: int = 0
    filesize: int = 0
    webpage_url: str = ""
    thumbnail: str = ""
    info: dict = field(default_factory=dict)


def _num(value: str) -> float | None:
    value = (value or "").strip()
    if not value or value.upper() == "NA":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _creation_flags() -> int:
    if sys.platform == "win32":
        import subprocess

        return subprocess.CREATE_NO_WINDOW
    return 0


async def run_process(
    cmd: list[str], timeout: int = 180, cwd: Path | None = None
) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        cwd=str(cwd) if cwd else None,
        creationflags=_creation_flags(),
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return -1, "timeout"

    text = (stdout or b"").decode("utf-8", errors="replace")
    return proc.returncode or 0, text


async def run_process_stream(
    cmd: list[str],
    on_progress=None,
    timeout: int = 900,
) -> tuple[int, str]:
    """Jarayonni ishga tushiradi va progress qatorlarini o'qiydi."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        creationflags=_creation_flags(),
    )
    tail: list[str] = []

    async def reader() -> None:
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").rstrip()
            if not text:
                continue
            tail.append(text)
            if len(tail) > 300:
                del tail[:100]
            if on_progress and text.startswith("PROG|"):
                parts = text[5:].split("|")
                if len(parts) == 4:
                    try:
                        await on_progress(
                            _num(parts[0]), _num(parts[1]), _num(parts[2]), _num(parts[3])
                        )
                    except Exception:
                        logger.debug("Progress callback xatosi", exc_info=True)

    reader_task = asyncio.create_task(reader())
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        reader_task.cancel()
        return -1, "\n".join(tail[-40:]) + "\ntimeout"

    await reader_task
    return proc.returncode or 0, "\n".join(tail[-40:])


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


def _mode_settings(mode: str) -> tuple[int, int, list[str]]:
    """(limit_mb, timeout, yt-dlp parametrlari) qaytaradi."""
    from config import MAX_MOVIE_MB, MAX_MUSIC_MB, MAX_VIDEO_MB

    if mode == "movie":
        return (
            MAX_MOVIE_MB,
            6 * 60 * 60,
            [
                "-f",
                "bv*[height<=1080]+ba/b[height<=1080]/b",
                "-S",
                "vcodec:h264,acodec:aac,res:1080",
                "--merge-output-format",
                "mp4",
                "--concurrent-fragments",
                "16",
            ],
        )
    if mode == "video":
        return (
            MAX_VIDEO_MB,
            30 * 60,
            [
                "-f",
                "bv*[height<=1080]+ba/b[height<=1080]/b",
                "-S",
                "vcodec:h264,acodec:aac,res:1080,ext:mp4:m4a",
                "--merge-output-format",
                "mp4",
                "--match-filter",
                "duration <? 1200",
                "--concurrent-fragments",
                "16",
            ],
        )
    return (
        MAX_MUSIC_MB,
        15 * 60,
        [
            "-f",
            "bestaudio[ext=m4a]/bestaudio/best",
            "-x",
            "--audio-format",
            "mp3",
            "--audio-quality",
            "5",
            "--match-filter",
            "duration <? 7200",
            "--concurrent-fragments",
            "10",
        ],
    )


def _pick_file(target_dir: Path) -> Path | None:
    files = []
    for item in target_dir.iterdir():
        if not item.is_file():
            continue
        name = item.name.lower()
        if name.endswith((".part", ".ytdl", ".tmp", ".json", ".jpg", ".jpeg", ".png", ".webp")):
            continue
        files.append(item)
    if not files:
        return None
    return max(files, key=lambda item: item.stat().st_size)


def _load_info(target_dir: Path) -> dict:
    info_path = target_dir / "media.info.json"
    if not info_path.exists():
        return {}
    try:
        return json.loads(info_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        logger.warning("info.json o'qilmadi", exc_info=True)
        return {}


async def download_media(
    url: str,
    target_dir: Path,
    mode: str = "music",
    search: bool = False,
    on_progress=None,
    timeout: int | None = None,
) -> DownloadResult | None:
    """yt-dlp orqali media yuklaydi: music / video / movie."""
    target_dir.mkdir(parents=True, exist_ok=True)
    limit_mb, default_timeout, extra = _mode_settings(mode)

    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--playlist-items",
        "1",
        "--max-downloads",
        "1",
        "--force-ipv4",
        "--no-warnings",
        "--newline",
        "--socket-timeout",
        "30",
        "--retries",
        "5",
        "--fragment-retries",
        "10",
        "--max-filesize",
        f"{limit_mb}M",
        "--ffmpeg-location",
        str(FFMPEG_DIR),
        "--write-info-json",
        "--no-mtime",
        "--progress-template",
        "download:PROG|%(progress.downloaded_bytes)s|"
        "%(progress.total_bytes)s|%(progress.speed)s|%(progress.eta)s",
        "-o",
        str(target_dir / "media.%(ext)s"),
        *extra,
    ]
    cmd.append(f"ytsearch1:{url}" if search else url)

    code, output = await run_process_stream(
        cmd, on_progress=on_progress, timeout=timeout or default_timeout
    )
    path = _pick_file(target_dir)
    if code != 0:
        # --max-downloads 1 ba'zan muvaffaqiyatli yuklashdan keyin 101 kod bilan
        # tugaydi. Tayyor "media.<ext>" fayli bo'lsa, uni natija deb qabul qilamiz.
        if path is None or path.stem != "media":
            logger.warning("yt-dlp xato (%s): %s", code, output[-800:])
            return None
        if code == 101:
            logger.info("yt-dlp 101 qaytardi, lekin fayl tayyor: %s", path.name)
        else:
            logger.warning(
                "yt-dlp %s qaytardi, lekin fayl tayyor: %s", code, path.name
            )
    if path is None:
        return None

    info = _load_info(target_dir)
    try:
        duration = int(float(info.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0

    return DownloadResult(
        path=path,
        title=(info.get("title") or "").strip(),
        uploader=(info.get("uploader") or info.get("channel") or "").strip(),
        duration=duration,
        webpage_url=(info.get("webpage_url") or url).strip(),
        thumbnail=(info.get("thumbnail") or "").strip(),
        width=int(info.get("width") or 0),
        height=int(info.get("height") or 0),
        info=info,
    )


async def get_direct_url(url: str) -> str | None:
    """Katta fayl uchun to'g'ridan-to'g'ri (vaqtinchalik) havola."""
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--force-ipv4",
        "--no-warnings",
        "--socket-timeout",
        "20",
        "-f",
        "b[ext=mp4][height<=1080]/b[height<=1080]/b",
        "-g",
        url,
    ]
    code, output = await run_process(cmd, timeout=90)
    if code != 0:
        return None
    for line in reversed(output.splitlines()):
        value = line.strip()
        if value.startswith("http"):
            return value
    return None


def _combined_formats(info: dict) -> list[dict]:
    formats = info.get("formats") or []
    if isinstance(info.get("url"), str) and info.get("url"):
        formats = [*formats, info]
    result = []
    for fmt in formats:
        if not isinstance(fmt, dict):
            continue
        url = (fmt.get("url") or "").strip()
        if not url.startswith("http"):
            continue
        vcodec = fmt.get("vcodec")
        acodec = fmt.get("acodec")
        if vcodec == "none" or acodec == "none":
            continue
        if vcodec is None and acodec is None:
            # Generic to'g'ridan-to'g'ri fayl: codec ma'lumoti yo'q.
            if (fmt.get("ext") or "").lower() not in (
                "mp4",
                "webm",
                "mkv",
                "mov",
                "flv",
            ):
                continue
        protocol = (fmt.get("protocol") or "").lower()
        if "m3u8" in protocol or url.lower().split("?")[0].endswith(".m3u8"):
            continue
        result.append(fmt)
    return result


def _estimate_size(info: dict) -> int:
    duration = float(info.get("duration") or 0)

    def size_of(fmt: dict) -> int:
        value = fmt.get("filesize") or fmt.get("filesize_approx") or 0
        if not value and fmt.get("tbr") and duration:
            value = float(fmt["tbr"]) * 1000 / 8 * duration
        return int(value)

    def known(fmt: dict) -> int:
        return 1 if (fmt.get("filesize") or fmt.get("filesize_approx")) else 0

    combined = _combined_formats(info)
    if combined:
        best = max(
            combined,
            key=lambda f: (
                known(f),
                f.get("height") or 0,
                f.get("tbr") or 0,
            ),
        )
        if size_of(best):
            return size_of(best)

    formats = [f for f in (info.get("formats") or []) if isinstance(f, dict)]
    videos = [
        f
        for f in formats
        if (f.get("vcodec") or "none") != "none"
        and (f.get("acodec") or "none") == "none"
        and (f.get("height") or 0) <= 1080
    ]
    audios = [
        f
        for f in formats
        if (f.get("acodec") or "none") != "none"
        and (f.get("vcodec") or "none") == "none"
    ]
    total = 0
    if videos:
        best = max(
            videos,
            key=lambda f: (
                f.get("height") or 0,
                known(f),
                size_of(f),
                f.get("tbr") or 0,
            ),
        )
        total += size_of(best)
    if audios:
        best = max(
            audios,
            key=lambda f: (known(f), size_of(f), f.get("abr") or f.get("tbr") or 0),
        )
        total += size_of(best)
    if total:
        return total
    return int(info.get("filesize") or info.get("filesize_approx") or 0)


async def probe_direct(url: str, timeout: int = 40) -> ProbeResult | None:
    """Kinoni to'liq yuklamasdan metadata va imkon bo'lsa tayyor havola oladi."""
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--playlist-items",
        "1",
        "--force-ipv4",
        "--no-warnings",
        "--socket-timeout",
        "20",
        "--retries",
        "2",
        "--skip-download",
        "-j",
        url,
    ]
    code, output = await run_process(cmd, timeout=timeout)
    if code != 0:
        logger.warning("Tezkor probe xato (%s): %s", code, output[-500:])
        return None

    info: dict | None = None
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            candidate = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and candidate.get("title"):
            info = candidate
            break

    if info is None:
        start = output.find("{")
        end = output.rfind("}")
        if start >= 0 and end > start:
            try:
                candidate = json.loads(output[start : end + 1])
            except json.JSONDecodeError:
                candidate = None
            if isinstance(candidate, dict):
                info = candidate

    if not info:
        return None

    direct = ""
    combined = _combined_formats(info)
    if combined:
        best = max(combined, key=lambda f: (f.get("height") or 0, f.get("tbr") or 0))
        direct = (best.get("url") or "").strip()

    try:
        duration = int(float(info.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0

    return ProbeResult(
        direct_url=direct,
        title=(info.get("title") or "").strip(),
        uploader=(info.get("uploader") or info.get("channel") or "").strip(),
        duration=duration,
        filesize=_estimate_size(info),
        webpage_url=(info.get("webpage_url") or url).strip(),
        thumbnail=(info.get("thumbnail") or "").strip(),
        info=info,
    )


async def make_thumbnail(video: Path, target: Path, at: int = 2) -> Path | None:
    for position in (at, 0):
        cmd = [
            str(FFMPEG),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            str(position),
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            "scale=320:-2",
            str(target),
        ]
        code, _ = await run_process(cmd, timeout=90)
        if code == 0 and target.exists() and target.stat().st_size > 0:
            return target
    return None


async def prepare_cover(source: Path, target: Path) -> Path | None:
    """Har qanday rasmni Telegram uchun 320x320 JPEG muqovaga aylantiradi."""
    cmd = [
        str(FFMPEG),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vf",
        "scale=320:320:force_original_aspect_ratio=increase,crop=320:320",
        "-frames:v",
        "1",
        "-q:v",
        "5",
        str(target),
    ]
    code, _ = await run_process(cmd, timeout=60)
    if code == 0 and target.exists() and target.stat().st_size > 0:
        return target
    return None


async def compress_video(
    source: Path, target: Path, max_bytes: int, duration: int = 0
) -> Path | None:
    """Videoni Telegram chegarasiga sig'adigan qilib siqadi."""
    if not duration:
        duration = 1
    for height, crf in ((720, 28), (480, 30), (360, 33)):
        cmd = [
            str(FFMPEG),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vf",
            f"scale=-2:{height}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            str(crf),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(target),
        ]
        code, _ = await run_process(cmd, timeout=3600)
        if code == 0 and target.exists() and target.stat().st_size <= max_bytes:
            return target
        target.unlink(missing_ok=True)
    return None


async def compress_audio(
    source: Path, target: Path, max_bytes: int
) -> Path | None:
    """Audioni kichikroq bitrate bilan qayta kodlaydi."""
    for bitrate in (128, 96, 64, 48):
        cmd = [
            str(FFMPEG),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vn",
            "-c:a",
            "libmp3lame",
            "-b:a",
            f"{bitrate}k",
            str(target),
        ]
        code, _ = await run_process(cmd, timeout=1800)
        if code == 0 and target.exists() and target.stat().st_size <= max_bytes:
            return target
        target.unlink(missing_ok=True)
    return None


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
