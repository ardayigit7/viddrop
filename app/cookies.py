"""Cookie management helpers for Netscape cookies.txt files."""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass

from app.config import COOKIES_FILE, get_active_cookies_path


@dataclass
class CookieStatus:
    configured: bool
    source: str  # "uploaded" | "env" | "none"
    cookie_count: int
    domains: list[str]
    size_bytes: int


def parse_netscape_cookies(content: str) -> tuple[int, list[str]]:
    """Validate Netscape cookies.txt format and return (count, sorted top domains)."""
    count = 0
    domains: set[str] = set()

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_") :]
        elif line.startswith("#"):
            continue

        parts = line.split("\t")
        if len(parts) < 7:
            continue

        domain = parts[0].lstrip(".").lower()
        if "." in domain:
            count += 1
            # Collapse subdomains to registrable-ish top 2 labels for clean display
            labels = domain.split(".")
            if len(labels) >= 2:
                domains.add(".".join(labels[-2:]))
            else:
                domains.add(domain)

    return count, sorted(domains)


def get_cookie_status() -> CookieStatus:
    """Inspect active cookies without exposing sensitive values."""
    path, source = get_active_cookies_path()
    if not path:
        return CookieStatus(
            configured=False,
            source="none",
            cookie_count=0,
            domains=[],
            size_bytes=0,
        )

    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        count, domains = parse_netscape_cookies(content)
        return CookieStatus(
            configured=count > 0,
            source=source,
            cookie_count=count,
            domains=domains,
            size_bytes=path.stat().st_size,
        )
    except Exception:
        return CookieStatus(
            configured=False,
            source="none",
            cookie_count=0,
            domains=[],
            size_bytes=0,
        )


def save_uploaded_cookies(content: str) -> CookieStatus:
    """Validate and save Netscape cookies.txt content."""
    normalized = content.replace("\r\n", "\n").strip() + "\n"
    count, _ = parse_netscape_cookies(normalized)
    if count == 0:
        raise ValueError(
            "Geçerli Netscape cookies.txt satırı bulunamadı. "
            "Tarayıcıdan 'Get cookies.txt LOCALLY' eklentisiyle Netscape formatında dışa aktar."
        )

    if not normalized.startswith("# Netscape HTTP Cookie File"):
        normalized = "# Netscape HTTP Cookie File\n" + normalized

    COOKIES_FILE.write_text(normalized, encoding="utf-8")
    os.chmod(COOKIES_FILE, 0o600)
    return get_cookie_status()


def delete_uploaded_cookies() -> CookieStatus:
    """Delete uploaded cookies file (env cookies remain if set via secret)."""
    if COOKIES_FILE.exists():
        COOKIES_FILE.unlink()
    return get_cookie_status()


def encode_cookies_b64(content: str) -> str:
    """Encode validated cookies text to base64 for Hugging Face / Render env secrets."""
    count, _ = parse_netscape_cookies(content)
    if count == 0:
        raise ValueError("Geçerli cookie satırı bulunamadı.")
    return base64.b64encode(content.encode("utf-8")).decode("ascii")
