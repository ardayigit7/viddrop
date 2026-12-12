"""Self-updating engine for yt-dlp so platform extractors stay up to date."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from typing import Any

from app.config import STATE_FILE

_update_lock = asyncio.Lock()


def _read_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _write_state(data: dict[str, Any]) -> None:
    try:
        STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


async def get_ytdlp_version() -> str:
    """Query the installed yt-dlp version via subprocess so updates show immediately."""
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "yt_dlp",
            "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        version = stdout.decode("utf-8", errors="replace").strip()
        return version or "unknown"
    except Exception:
        return "not-installed"


def get_last_update_info() -> dict[str, Any]:
    state = _read_state()
    return {
        "last_checked_at": state.get("last_checked_at"),
        "last_updated_at": state.get("last_updated_at"),
        "channel": state.get("channel", "stable"),
        "last_status": state.get("last_status"),
    }


async def update_ytdlp(nightly: bool = False) -> dict[str, Any]:
    """Upgrade yt-dlp (and yt-dlp-ejs / default extras) via pip without restarting."""
    if _update_lock.locked():
        return {
            "ok": False,
            "busy": True,
            "message": "Güncelleme zaten devam ediyor, lütfen birkaç saniye bekle.",
        }

    async with _update_lock:
        old_version = await get_ytdlp_version()
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--upgrade",
            "--no-cache-dir",
        ]
        if nightly:
            cmd.append("--pre")
        cmd.append("yt-dlp[default,curl-cffi]")

        started = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180)
            elapsed = round(time.monotonic() - started, 1)
            out_text = stdout.decode("utf-8", errors="replace").strip()
            err_text = stderr.decode("utf-8", errors="replace").strip()

            new_version = await get_ytdlp_version()
            now_iso = datetime.now(timezone.utc).isoformat()
            changed = new_version != old_version and proc.returncode == 0

            state = _read_state()
            state["last_checked_at"] = now_iso
            state["channel"] = "nightly" if nightly else "stable"
            if changed:
                state["last_updated_at"] = now_iso
            state["last_status"] = "ok" if proc.returncode == 0 else "error"
            _write_state(state)

            if proc.returncode != 0:
                tail = (err_text or out_text)[-500:]
                return {
                    "ok": False,
                    "old_version": old_version,
                    "new_version": new_version,
                    "changed": False,
                    "elapsed_sec": elapsed,
                    "message": f"Güncelleme başarısız oldu: {tail}",
                }

            msg = (
                f"yt-dlp güncellendi: {old_version} → {new_version}"
                if changed
                else f"yt-dlp zaten en güncel sürümde ({new_version})."
            )
            return {
                "ok": True,
                "old_version": old_version,
                "new_version": new_version,
                "changed": changed,
                "channel": "nightly" if nightly else "stable",
                "elapsed_sec": elapsed,
                "message": msg,
            }
        except asyncio.TimeoutError:
            return {
                "ok": False,
                "old_version": old_version,
                "new_version": old_version,
                "changed": False,
                "message": "Güncelleme zaman aşımına uğradı (180 sn).",
            }
        except Exception as exc:
            return {
                "ok": False,
                "old_version": old_version,
                "new_version": old_version,
                "changed": False,
                "message": f"Güncelleme hatası: {exc}",
            }
