"""Configuration and environment helpers for VidDrop."""

from __future__ import annotations

import base64
import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

DATA_DIR = Path(os.getenv("VIDDROP_DATA_DIR", "/tmp/viddrop_data")).resolve()
DOWNLOADS_DIR = DATA_DIR / "downloads"
COOKIES_FILE = DATA_DIR / "cookies.txt"
ENV_COOKIES_FILE = DATA_DIR / "env_cookies.txt"
STATE_FILE = DATA_DIR / "state.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

ACCESS_KEY: str = os.getenv("ACCESS_KEY", "").strip()
AUTO_UPDATE_HOURS: float = float(os.getenv("AUTO_UPDATE_HOURS", "24"))
FILE_TTL_SECONDS: int = int(os.getenv("FILE_TTL_SECONDS", "900"))  # 15 min
MAX_CONCURRENT_JOBS: int = int(os.getenv("MAX_CONCURRENT_JOBS", "2"))
PORT: int = int(os.getenv("PORT", "7860"))


def bootstrap_env_cookies() -> bool:
    """Decode YTDLP_COOKIES_B64 env var into a runtime cookie file if present."""
    raw_b64 = os.getenv("YTDLP_COOKIES_B64", "").strip()
    if not raw_b64:
        return False
    try:
        decoded = base64.b64decode(raw_b64).decode("utf-8")
        if decoded.strip():
            ENV_COOKIES_FILE.write_text(decoded, encoding="utf-8")
            os.chmod(ENV_COOKIES_FILE, 0o600)
            return True
    except Exception:
        return False
    return False


def get_active_cookies_path() -> tuple[Path | None, str]:
    """Return active cookies file path and source ('uploaded', 'env', or 'none')."""
    if COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
        return COOKIES_FILE, "uploaded"
    if ENV_COOKIES_FILE.exists() and ENV_COOKIES_FILE.stat().st_size > 0:
        return ENV_COOKIES_FILE, "env"
    return None, "none"


def find_ffmpeg_path() -> str | None:
    """Find system ffmpeg or fall back to imageio-ffmpeg's bundled static binary."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    return None


def find_ffprobe_path() -> str | None:
    """Find system ffprobe if available."""
    return shutil.which("ffprobe")


def find_js_runtime() -> tuple[str | None, str | None]:
    """Detect available JavaScript runtime for yt-dlp EJS (YouTube 2026+).

    Returns (runtime_name, binary_path). Prefers deno, falls back to node.
    """
    deno = shutil.which("deno")
    if deno:
        return "deno", deno

    for candidate in (
        Path.home() / ".deno" / "bin" / "deno",
        Path("/usr/local/bin/deno"),
    ):
        if candidate.exists() and os.access(candidate, os.X_OK):
            return "deno", str(candidate)

    node = shutil.which("node")
    if node:
        return "node", node

    # Check common user-local node paths (e.g. ~/.local/node*/bin/node)
    local_dir = Path.home() / ".local"
    if local_dir.exists():
        for node_bin in sorted(local_dir.glob("node*/bin/node"), reverse=True):
            if node_bin.exists() and os.access(node_bin, os.X_OK):
                return "node", str(node_bin)

    return None, None
