"""Core yt-dlp + ffmpeg download & iOS compatibility engine for VidDrop."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import shutil
import socket
import sys
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.config import (
    DATA_DIR,
    DOWNLOADS_DIR,
    FILE_TTL_SECONDS,
    MAX_CONCURRENT_JOBS,
    find_ffmpeg_path,
    find_js_runtime,
    get_active_cookies_path,
)

URL_REGEX = re.compile(r"https?://[^\s<>\"'\]\)]+", re.IGNORECASE)

PLATFORM_LABELS = {
    "youtube": "YouTube",
    "youtubetab": "YouTube",
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "twitter": "X (Twitter)",
    "x": "X (Twitter)",
    "reddit": "Reddit",
    "facebook": "Facebook",
    "vimeo": "Vimeo",
    "twitch": "Twitch",
    "dailymotion": "Dailymotion",
    "soundcloud": "SoundCloud",
    "pinterest": "Pinterest",
    "threads": "Threads",
    "bluesky": "Bluesky",
    "kick": "Kick",
    "bilibili": "Bilibili",
}

STANDARD_HEIGHTS = [2160, 1440, 1080, 720, 480, 360]


@dataclass
class DownloadJob:
    job_id: str
    url: str
    mode: str  # "video" | "audio"
    quality: str  # "best" | "2160" | "1440" | "1080" | "720" | "480" | "360" | "m4a" | "mp3"
    ios_compat: bool = True
    item_index: int | None = None
    status: str = "queued"  # queued | downloading | processing | ready | error
    status_text: str = "Sıraya alındı..."
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    title: str = ""
    platform: str = ""
    file_path: Path | None = None
    download_filename: str = ""
    content_type: str = "video/mp4"
    filesize: int = 0
    error: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "status_text": self.status_text,
            "progress": round(self.progress, 1),
            "speed": self.speed,
            "eta": self.eta,
            "title": self.title,
            "platform": self.platform,
            "filename": self.download_filename,
            "content_type": self.content_type,
            "filesize": self.filesize,
            "filesize_human": format_bytes(self.filesize) if self.filesize else "",
            "download_url": f"/api/files/{self.job_id}" if self.status == "ready" else None,
            "error": self.error,
        }


JOBS: dict[str, DownloadJob] = {}
_DOWNLOAD_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_JOBS)


def extract_url(raw_input: str) -> str:
    """Extract the first http(s) URL from pasted/shared text."""
    text = (raw_input or "").strip()
    match = URL_REGEX.search(text)
    if not match:
        raise ValueError("Geçerli bir video bağlantısı (https://...) bulunamadı.")
    url = match.group(0).rstrip(".,;:!?")
    validate_public_url(url)
    return url


def validate_public_url(url: str) -> None:
    """Basic SSRF guard: require http(s) and block loopback/private targets."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Sadece http:// ve https:// bağlantıları desteklenir.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Bağlantıda alan adı bulunamadı.")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ValueError("Yerel ağ adresleri güvenlik nedeniyle engellendi.")

    try:
        ip = ipaddress.ip_address(host)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            raise ValueError("Özel/yerel IP adresleri güvenlik nedeniyle engellendi.")
    except ValueError as exc:
        if "güvenlik nedeniyle" in str(exc):
            raise
        # Hostname, not literal IP; verify resolved IPs aren't private
        try:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
            for info in infos[:4]:
                addr = ipaddress.ip_address(info[4][0])
                if (
                    addr.is_private
                    or addr.is_loopback
                    or addr.is_link_local
                    or addr.is_reserved
                ):
                    raise ValueError("Hedef adres yerel ağa çözümleniyor, engellendi.")
        except socket.gaierror:
            # Let yt-dlp handle transient DNS errors or offline environments clearly
            pass


def format_bytes(size: int | float | None) -> str:
    if not size or size <= 0:
        return ""
    units = ["B", "KB", "MB", "GB"]
    val = float(size)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return ""


def format_duration(seconds: int | float | None) -> str:
    if seconds is None or seconds < 0:
        return ""
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def sanitize_filename(name: str, ext: str) -> str:
    """Create a clean filename keeping Turkish letters while stripping unsafe chars."""
    clean = (name or "video").strip()
    clean = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip(" .")
    if len(clean) > 85:
        clean = clean[:85].rstrip(" .")
    if not clean:
        clean = "video"
    ext_clean = ext.lstrip(".").lower() or "mp4"
    return f"{clean}.{ext_clean}"


def ascii_fallback_filename(filename: str) -> str:
    """Produce an ASCII-only fallback name for Content-Disposition header."""
    tr_map = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    mapped = filename.translate(tr_map)
    normalized = unicodedata.normalize("NFKD", mapped).encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^A-Za-z0-9._ -]+", "", normalized).strip()
    return normalized or "video.mp4"


def get_ffmpeg_dir_for_ytdlp() -> tuple[str | None, str | None]:
    """Return (ffmpeg_location_dir, ffmpeg_binary_path).

    Creates a clean `ffmpeg` symlink if the resolved binary has a non-standard name
    (such as imageio-ffmpeg's `ffmpeg-macos-aarch64-v7.1`), so yt-dlp always finds it.
    """
    ffmpeg_bin = find_ffmpeg_path()
    if not ffmpeg_bin:
        return None, None

    bin_path = Path(ffmpeg_bin)
    if bin_path.name == "ffmpeg":
        return str(bin_path.parent), str(bin_path)

    shim_dir = DATA_DIR / "bin"
    shim_dir.mkdir(parents=True, exist_ok=True)
    shim_link = shim_dir / "ffmpeg"
    try:
        if shim_link.is_symlink() or shim_link.exists():
            if shim_link.resolve() != bin_path.resolve():
                shim_link.unlink()
                shim_link.symlink_to(bin_path)
        else:
            shim_link.symlink_to(bin_path)
        return str(shim_dir), str(bin_path)
    except Exception:
        return str(bin_path), str(bin_path)


def build_base_ytdlp_cmd() -> list[str]:
    """Construct base yt-dlp command with 2026 JS runtime, ffmpeg, and cookies."""
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-color",
        "--no-warnings",
        "--geo-bypass",
    ]

    ffmpeg_loc, _ = get_ffmpeg_dir_for_ytdlp()
    if ffmpeg_loc:
        cmd.extend(["--ffmpeg-location", ffmpeg_loc])

    js_name, js_path = find_js_runtime()
    if js_name and js_path:
        cmd.extend(["--js-runtimes", f"{js_name}:{js_path}"])
        cmd.extend(["--remote-components", "ejs:github"])

    cookies_path, _ = get_active_cookies_path()
    if cookies_path:
        cmd.extend(["--cookies", str(cookies_path)])

    return cmd


def _friendly_platform(extractor_key: str, extractor: str) -> str:
    key = (extractor_key or extractor or "").lower()
    for prefix, label in PLATFORM_LABELS.items():
        if key.startswith(prefix):
            return label
    return extractor_key or extractor or "Web Video"


def _estimate_format_size(fmt: dict[str, Any], duration: float | None) -> int:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if size and size > 0:
        return int(size)
    tbr = fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr")
    if tbr and duration and duration > 0:
        return int((float(tbr) * 1000.0 / 8.0) * float(duration))
    return 0


def _build_quality_options(info: dict[str, Any]) -> list[dict[str, Any]]:
    """Build clean iOS-friendly quality presets from yt-dlp format list."""
    formats = info.get("formats") or []
    duration = info.get("duration")

    best_audio_size = 0
    for f in formats:
        if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none"):
            est = _estimate_format_size(f, duration)
            if est > best_audio_size:
                best_audio_size = est

    height_best_size: dict[int, int] = {}
    max_height = 0
    for f in formats:
        h = f.get("height")
        vcodec = f.get("vcodec")
        if not h or vcodec == "none":
            continue
        h = int(h)
        if h > max_height:
            max_height = h

        # Snap close heights (e.g. 1088 -> 1080, 1920 vertical -> 1080)
        w = int(f.get("width") or 0)
        effective_h = min(h, w) if (w and h > w) else h
        bucket = None
        for std in STANDARD_HEIGHTS:
            if abs(effective_h - std) <= 60 or (effective_h >= std and bucket is None):
                bucket = std
                break
        if bucket is None:
            bucket = 360

        est = _estimate_format_size(f, duration)
        if f.get("acodec") in (None, "none") and best_audio_size:
            est += best_audio_size
        if est > height_best_size.get(bucket, 0):
            height_best_size[bucket] = est

    options: list[dict[str, Any]] = [
        {
            "id": "best",
            "label": "En İyi Kalite",
            "badge": "Önerilen",
            "size_bytes": max(height_best_size.values(), default=0),
            "size_human": format_bytes(max(height_best_size.values(), default=0)),
        }
    ]

    for std in STANDARD_HEIGHTS:
        if std in height_best_size:
            badge = "4K" if std == 2160 else ("2K" if std == 1440 else ("Full HD" if std == 1080 else ("HD" if std == 720 else "")))
            options.append(
                {
                    "id": str(std),
                    "label": f"{std}p",
                    "badge": badge,
                    "size_bytes": height_best_size[std],
                    "size_human": format_bytes(height_best_size[std]),
                }
            )

    return options


def _humanize_ytdlp_error(stderr_text: str) -> str:
    """Turn noisy yt-dlp stderr into clear, actionable Turkish guidance."""
    lower = stderr_text.lower()
    if "sign in to confirm you" in lower or "not a bot" in lower:
        return (
            "YouTube bu sunucu IP'si için bot doğrulaması istedi. "
            "Ayarlar → Cookie Yönetimi bölümünden tarayıcı cookie dosyanı ekleyerek anında çözebilirsin."
        )
    if "login required" in lower or "cookies" in lower or "rate-limit" in lower or "logged-in" in lower:
        return (
            "Bu içerik giriş (cookie) gerektiriyor veya platform geçici hız limiti koydu. "
            "Ayarlar → Cookie Yönetimi bölümünden cookies.txt ekleyebilirsin."
        )
    if "private video" in lower or "video unavailable" in lower:
        return "Bu video gizli veya yayından kaldırılmış."
    if "unsupported url" in lower:
        return "Bu bağlantı desteklenmiyor veya doğrudan bir video sayfası değil."
    if "drm" in lower:
        return "Bu içerik DRM korumalı olduğu için indirilemez."

    lines = [ln.strip() for ln in stderr_text.splitlines() if ln.strip()]
    err_lines = [ln for ln in lines if "ERROR:" in ln]
    raw = err_lines[-1] if err_lines else (lines[-1] if lines else "Video bilgisi alınamadı.")
    return raw.replace("ERROR:", "").strip()


async def inspect_url(raw_url: str) -> dict[str, Any]:
    """Fetch video metadata and available qualities without downloading."""
    url = extract_url(raw_url)
    cmd = build_base_ytdlp_cmd() + [
        "--dump-single-json",
        "--no-playlist",
        "--socket-timeout",
        "20",
        url,
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=45)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("Bağlantı incelenirken zaman aşımına uğradı. Lütfen tekrar dene.")

    if proc.returncode != 0:
        err_msg = _humanize_ytdlp_error(stderr.decode("utf-8", errors="replace"))
        raise RuntimeError(err_msg)

    raw_json = stdout.decode("utf-8", errors="replace").strip()
    if not raw_json:
        raise RuntimeError("Video bilgisi boş döndü.")

    data = json.loads(raw_json)

    # Handle multi-video carousels (e.g. Instagram multi-slide or X multi-clip)
    items: list[dict[str, Any]] = []
    primary = data
    if data.get("_type") == "playlist" and data.get("entries"):
        entries = [e for e in data["entries"] if isinstance(e, dict)]
        if entries:
            primary = entries[0]
            if len(entries) > 1:
                for idx, entry in enumerate(entries[:15], start=1):
                    items.append(
                        {
                            "index": idx,
                            "title": entry.get("title") or f"Video {idx}",
                            "duration_human": format_duration(entry.get("duration")),
                            "thumbnail": entry.get("thumbnail") or "",
                        }
                    )

    thumbnail = primary.get("thumbnail") or data.get("thumbnail") or ""
    if not thumbnail and primary.get("thumbnails"):
        thumbs = [t for t in primary["thumbnails"] if t.get("url")]
        if thumbs:
            thumbnail = thumbs[-1]["url"]

    title = primary.get("title") or data.get("title") or "Video"
    uploader = primary.get("uploader") or primary.get("channel") or data.get("uploader") or ""
    duration = primary.get("duration")
    platform = _friendly_platform(
        primary.get("extractor_key") or data.get("extractor_key") or "",
        primary.get("extractor") or data.get("extractor") or "",
    )

    return {
        "url": url,
        "title": title,
        "uploader": uploader,
        "platform": platform,
        "duration": duration,
        "duration_human": format_duration(duration),
        "thumbnail": thumbnail,
        "is_carousel": len(items) > 1,
        "items": items,
        "qualities": _build_quality_options(primary),
        "audio_options": [
            {"id": "m4a", "label": "M4A", "badge": "iPhone Native"},
            {"id": "mp3", "label": "MP3", "badge": "Evrensel"},
        ],
    }


def _video_format_selector(quality: str) -> str:
    """Build yt-dlp format selector prioritizing iOS-native H.264/HEVC + AAC MP4."""
    if quality.isdigit():
        h = int(quality)
        # Note: support vertical videos (TikTok/Reels 1080x1920) cleanly by checking min side or height
        return (
            f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/"
            f"bv*[height<={h}][vcodec^=hvc1]+ba[ext=m4a]/"
            f"b[height<={h}][ext=mp4]/"
            f"bv*[height<={h}]+ba/"
            f"b[height<={h}]/best"
        )
    return (
        "bv*[vcodec^=avc1]+ba[ext=m4a]/"
        "bv*[vcodec^=hvc1]+ba[ext=m4a]/"
        "b[ext=mp4]/"
        "bv*+ba/best"
    )


async def _probe_codecs_with_ffmpeg(filepath: Path, ffmpeg_bin: str) -> dict[str, Any]:
    """Inspect video/audio codecs via `ffmpeg -i` (works even without ffprobe)."""
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin,
        "-hide_banner",
        "-i",
        str(filepath),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await asyncio.wait_for(proc.communicate(), timeout=20)
    text = stderr.decode("utf-8", errors="replace")

    vcodec = ""
    vtag = ""
    pix_fmt = ""
    acodec = ""
    has_audio = False

    for line in text.splitlines():
        if "Video:" in line and not vcodec:
            m = re.search(r"Video:\s*([a-zA-Z0-9_]+)", line)
            if m:
                vcodec = m.group(1).lower()
            tag_m = re.search(r"\(([a-zA-Z0-9]{4})\s*/\s*0x", line)
            if tag_m:
                vtag = tag_m.group(1).lower()
            if "yuv420p10" in line or "p010" in line:
                pix_fmt = "10bit"
            elif "yuv420p" in line:
                pix_fmt = "yuv420p"
        elif "Audio:" in line and not acodec:
            has_audio = True
            m = re.search(r"Audio:\s*([a-zA-Z0-9_]+)", line)
            if m:
                acodec = m.group(1).lower()

    return {
        "vcodec": vcodec,
        "vtag": vtag,
        "pix_fmt": pix_fmt,
        "acodec": acodec,
        "has_audio": has_audio,
    }


async def ensure_ios_compatible_mp4(filepath: Path, job: DownloadJob | None = None) -> Path:
    """Guarantee an iOS Photos-playable MP4 (H.264 or hvc1 HEVC + AAC + faststart)."""
    _, ffmpeg_bin = get_ffmpeg_dir_for_ytdlp()
    if not ffmpeg_bin:
        return filepath

    info = await _probe_codecs_with_ffmpeg(filepath, ffmpeg_bin)
    vcodec = info["vcodec"]
    vtag = info["vtag"]
    pix_fmt = info["pix_fmt"]
    acodec = info["acodec"]
    has_audio = info["has_audio"]

    video_ok = (vcodec == "h264" and pix_fmt != "10bit") or (
        vcodec == "hevc" and vtag == "hvc1"
    )
    video_copyable = (vcodec == "h264" and pix_fmt != "10bit") or vcodec == "hevc"
    audio_ok = (not has_audio) or (acodec in ("aac", "mp3", "alac"))
    container_ok = filepath.suffix.lower() == ".mp4"

    if video_ok and audio_ok and container_ok:
        return filepath

    out_path = filepath.with_name(f"{filepath.stem}_ios.mp4")
    cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", str(filepath)]

    if video_copyable:
        if job:
            job.status_text = "iPhone için hızlı paketleniyor (remux)..."
        cmd.extend(["-c:v", "copy"])
        if vcodec == "hevc":
            cmd.extend(["-tag:v", "hvc1"])
    else:
        if job:
            job.status_text = "iPhone Galeri uyumu için H.264'e dönüştürülüyor..."
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
            ]
        )

    if has_audio:
        if audio_ok:
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
    else:
        cmd.append("-an")

    cmd.extend(["-movflags", "+faststart", str(out_path)])

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await asyncio.wait_for(proc.communicate(), timeout=300)
    if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
        try:
            filepath.unlink()
        except OSError:
            pass
        return out_path

    # If ffmpeg conversion failed for any reason, keep original playable file
    if out_path.exists():
        out_path.unlink(missing_ok=True)
    return filepath


async def execute_download_job(job: DownloadJob) -> DownloadJob:
    """Run yt-dlp download and post-process for iPhone compatibility."""
    job_dir = DOWNLOADS_DIR / job.job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    async with _DOWNLOAD_SEMAPHORE:
        job.status = "downloading"
        job.status_text = "Bağlantı çözülüyor..."
        job.progress = 2.0

        try:
            url = extract_url(job.url)
            out_template = str(job_dir / "media.%(ext)s")

            cmd = build_base_ytdlp_cmd() + [
                "--newline",
                "--no-part",
                "--socket-timeout",
                "25",
                "--retries",
                "3",
                "--fragment-retries",
                "5",
                "--write-info-json",
                "--progress-template",
                "download:VIDDROP_PROG|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
                "-o",
                out_template,
            ]

            if job.item_index and job.item_index > 0:
                cmd.extend(["--playlist-items", str(job.item_index)])
            else:
                cmd.append("--no-playlist")

            if job.mode == "audio":
                audio_fmt = "mp3" if job.quality == "mp3" else "m4a"
                cmd.extend(
                    [
                        "-f",
                        "bestaudio/best",
                        "-x",
                        "--audio-format",
                        audio_fmt,
                        "--audio-quality",
                        "0",
                        "--add-metadata",
                    ]
                )
            else:
                cmd.extend(
                    [
                        "-f",
                        _video_format_selector(job.quality),
                        "--merge-output-format",
                        "mp4",
                        "--remux-video",
                        "mp4",
                        "--postprocessor-args",
                        "Merger+ffmpeg:-movflags +faststart",
                    ]
                )

            cmd.append(url)

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stderr_chunks: list[str] = []

            async def _read_stderr() -> None:
                assert proc.stderr is not None
                while True:
                    line = await proc.stderr.readline()
                    if not line:
                        break
                    stderr_chunks.append(line.decode("utf-8", errors="replace"))

            stderr_task = asyncio.create_task(_read_stderr())

            assert proc.stdout is not None
            while True:
                raw_line = await proc.stdout.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if line.startswith("VIDDROP_PROG|"):
                    parts = line.split("|")
                    if len(parts) >= 4:
                        pct_str = parts[1].strip().rstrip("%").strip()
                        try:
                            pct = float(pct_str)
                            # Keep headroom up to 92% for post-processing
                            job.progress = max(job.progress, min(92.0, pct * 0.92))
                        except ValueError:
                            pass
                        spd = parts[2].strip()
                        eta = parts[3].strip()
                        job.speed = "" if spd in ("N/A", "Unknown B/s", "") else spd
                        job.eta = "" if eta in ("N/A", "Unknown", "") else eta
                        job.status = "downloading"
                        job.status_text = "Video indiriliyor..." if job.mode == "video" else "Ses indiriliyor..."
                elif any(
                    marker in line
                    for marker in ("[Merger]", "[VideoRemuxer]", "[ExtractAudio]", "[Fixup")
                ):
                    job.status = "processing"
                    job.progress = max(job.progress, 93.0)
                    job.speed = ""
                    job.eta = ""
                    job.status_text = "Dosya birleştiriliyor..."

            await stderr_task
            rc = await proc.wait()

            if rc != 0:
                err_msg = _humanize_ytdlp_error("".join(stderr_chunks))
                raise RuntimeError(err_msg)

            # Read title & platform from info json if generated
            info_files = list(job_dir.glob("*.info.json"))
            if info_files:
                try:
                    meta = json.loads(info_files[0].read_text(encoding="utf-8", errors="replace"))
                    job.title = meta.get("title") or job.title or "video"
                    job.platform = _friendly_platform(
                        meta.get("extractor_key", ""),
                        meta.get("extractor", ""),
                    )
                except Exception:
                    pass
                for inf in info_files:
                    inf.unlink(missing_ok=True)

            # Locate resulting media file
            candidates = [
                p
                for p in job_dir.iterdir()
                if p.is_file()
                and not p.name.endswith((".json", ".part", ".ytdl", ".webp", ".jpg", ".png"))
            ]
            if not candidates:
                raise RuntimeError("İndirilen medya dosyası bulunamadı.")

            media_file = max(candidates, key=lambda p: p.stat().st_size)

            if job.mode == "video" and job.ios_compat:
                job.status = "processing"
                job.progress = 96.0
                job.status_text = "iPhone Galeri uyumu kontrol ediliyor..."
                media_file = await ensure_ios_compatible_mp4(media_file, job=job)

            ext = media_file.suffix.lstrip(".").lower() or ("m4a" if job.mode == "audio" else "mp4")
            content_types = {
                "mp4": "video/mp4",
                "m4v": "video/mp4",
                "mov": "video/quicktime",
                "webm": "video/webm",
                "m4a": "audio/mp4",
                "mp3": "audio/mpeg",
                "opus": "audio/ogg",
            }

            job.file_path = media_file
            job.filesize = media_file.stat().st_size
            job.content_type = content_types.get(ext, "application/octet-stream")
            job.download_filename = sanitize_filename(job.title or "viddrop", ext)
            job.progress = 100.0
            job.speed = ""
            job.eta = ""
            job.status = "ready"
            job.status_text = "İndirmeye hazır!"
            job.finished_at = time.time()
            return job

        except Exception as exc:
            job.status = "error"
            job.error = str(exc)
            job.status_text = "Hata oluştu"
            job.finished_at = time.time()
            shutil.rmtree(job_dir, ignore_errors=True)
            return job


def create_job(
    url: str,
    mode: str = "video",
    quality: str = "best",
    ios_compat: bool = True,
    item_index: int | None = None,
    title: str = "",
) -> DownloadJob:
    job_id = uuid.uuid4().hex[:12]
    job = DownloadJob(
        job_id=job_id,
        url=url,
        mode="audio" if mode == "audio" else "video",
        quality=quality or ("m4a" if mode == "audio" else "best"),
        ios_compat=ios_compat,
        item_index=item_index,
        title=title,
    )
    JOBS[job_id] = job
    return job


def cleanup_expired_jobs() -> int:
    """Remove temporary downloaded files older than FILE_TTL_SECONDS."""
    now = time.time()
    removed = 0
    for job_id in list(JOBS.keys()):
        job = JOBS[job_id]
        ref_time = job.finished_at or job.created_at
        if job.status in ("ready", "error") and (now - ref_time) > FILE_TTL_SECONDS:
            job_dir = DOWNLOADS_DIR / job_id
            if job_dir.exists():
                shutil.rmtree(job_dir, ignore_errors=True)
            JOBS.pop(job_id, None)
            removed += 1

    # Also clean orphan folders left over after restart
    if DOWNLOADS_DIR.exists():
        for child in DOWNLOADS_DIR.iterdir():
            if child.is_dir() and child.name not in JOBS:
                try:
                    age = now - child.stat().st_mtime
                    if age > FILE_TTL_SECONDS:
                        shutil.rmtree(child, ignore_errors=True)
                        removed += 1
                except OSError:
                    pass
    return removed
