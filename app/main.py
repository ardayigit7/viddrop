"""VidDrop FastAPI server — fast iPhone PWA & iOS Shortcut video downloader."""

from __future__ import annotations

import asyncio
import secrets
import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from app.config import (
    ACCESS_KEY,
    AUTO_UPDATE_HOURS,
    DOWNLOADS_DIR,
    STATIC_DIR,
    bootstrap_env_cookies,
    find_ffmpeg_path,
    find_js_runtime,
)
from app.cookies import (
    delete_uploaded_cookies,
    encode_cookies_b64,
    get_cookie_status,
    save_uploaded_cookies,
)
from app.downloader import (
    JOBS,
    ascii_fallback_filename,
    cleanup_expired_jobs,
    create_job,
    execute_download_job,
    extract_url,
    inspect_url,
    resolve_fast_shortcut_stream,
    validate_public_url,
    warmup_ytdlp,
)
from app.updater import get_last_update_info, get_ytdlp_version, update_ytdlp


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(120)
        try:
            cleanup_expired_jobs()
        except Exception:
            pass


async def _auto_update_loop() -> None:
    if AUTO_UPDATE_HOURS <= 0:
        return
    await asyncio.sleep(90)
    interval_sec = max(3600.0, AUTO_UPDATE_HOURS * 3600.0)
    while True:
        try:
            info = get_last_update_info()
            last_str = info.get("last_checked_at")
            should_run = True
            if last_str:
                try:
                    last_dt = datetime.fromisoformat(last_str)
                    elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
                    should_run = elapsed >= interval_sec
                except Exception:
                    should_run = True
            if should_run:
                await update_ytdlp(nightly=False)
        except Exception:
            pass
        await asyncio.sleep(3600)


async def _warmup_bg() -> None:
    await asyncio.to_thread(warmup_ytdlp)


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap_env_cookies()
    cleanup_expired_jobs()
    # Warm up yt_dlp module right after boot so first request has zero import lag
    warmup_task = asyncio.create_task(_warmup_bg())
    cleanup_task = asyncio.create_task(_cleanup_loop())
    update_task = asyncio.create_task(_auto_update_loop())
    try:
        yield
    finally:
        warmup_task.cancel()
        cleanup_task.cancel()
        update_task.cancel()


app = FastAPI(
    title="VidDrop",
    description="iPhone PWA & iOS Shortcut Video İndirici (yt-dlp + ffmpeg)",
    version="1.1.0",
    lifespan=lifespan,
)


def verify_access(
    x_access_key: str | None = Header(default=None, alias="X-Access-Key"),
    key: str | None = Query(default=None),
) -> None:
    """Enforce optional ACCESS_KEY protection when deployed publicly."""
    if not ACCESS_KEY:
        return
    provided = (x_access_key or key or "").strip()
    if not provided or not secrets.compare_digest(provided, ACCESS_KEY):
        raise HTTPException(
            status_code=401,
            detail="Erişim anahtarı (ACCESS_KEY) gerekli veya hatalı.",
        )


class InspectRequest(BaseModel):
    url: str


class CreateJobRequest(BaseModel):
    url: str
    mode: str = "video"
    quality: str = "best"
    ios_compat: bool = True
    item_index: int | None = None
    title: str = ""


class UpdateYtdlpRequest(BaseModel):
    nightly: bool = False


class CookieTextRequest(BaseModel):
    content: str


class AuthCheckRequest(BaseModel):
    key: str = ""


@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "auth_required": bool(ACCESS_KEY),
    }


@app.post("/api/auth/verify")
async def auth_verify(body: AuthCheckRequest) -> dict[str, Any]:
    if not ACCESS_KEY:
        return {"ok": True, "auth_required": False}
    ok = secrets.compare_digest((body.key or "").strip(), ACCESS_KEY)
    if not ok:
        raise HTTPException(status_code=401, detail="Erişim anahtarı hatalı.")
    return {"ok": True, "auth_required": True}


@app.get("/api/system", dependencies=[Depends(verify_access)])
async def system_info() -> dict[str, Any]:
    ytdlp_ver = await get_ytdlp_version()
    ffmpeg_path = find_ffmpeg_path()
    js_name, _ = find_js_runtime()
    cookie_stat = get_cookie_status()
    return {
        "ytdlp_version": ytdlp_ver,
        "ffmpeg_available": bool(ffmpeg_path),
        "js_runtime": js_name or "none",
        "auto_update_hours": AUTO_UPDATE_HOURS,
        "auth_required": bool(ACCESS_KEY),
        "update_info": get_last_update_info(),
        "cookies": {
            "configured": cookie_stat.configured,
            "source": cookie_stat.source,
            "cookie_count": cookie_stat.cookie_count,
            "domains": cookie_stat.domains,
        },
    }


@app.post("/api/inspect", dependencies=[Depends(verify_access)])
async def api_inspect(body: InspectRequest) -> dict[str, Any]:
    try:
        return await inspect_url(body.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Beklenmeyen hata: {exc}")


@app.get("/api/proxy-thumb", dependencies=[Depends(verify_access)])
async def proxy_thumb(url: str = Query(..., min_length=8)) -> Response:
    """Safely proxy remote thumbnails so Instagram/TikTok/X images load in iOS Safari."""
    try:
        validate_public_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        async with httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
            max_redirects=3,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
                ),
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            },
        ) as client:
            resp = await client.get(url)
            validate_public_url(str(resp.url))
            if resp.status_code != 200:
                raise HTTPException(status_code=502, detail="Kapak fotoğrafı alınamadı.")
            ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            if not ctype.startswith("image/"):
                raise HTTPException(status_code=415, detail="Geçersiz görsel içeriği.")
            if len(resp.content) > 6 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Görsel çok büyük.")
            return Response(
                content=resp.content,
                media_type=ctype,
                headers={"Cache-Control": "public, max-age=1800"},
            )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="Kapak görseli yüklenemedi.")


@app.post("/api/jobs", dependencies=[Depends(verify_access)])
async def api_create_job(body: CreateJobRequest) -> dict[str, Any]:
    try:
        clean_url = extract_url(body.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    job = create_job(
        url=clean_url,
        mode=body.mode,
        quality=body.quality,
        ios_compat=body.ios_compat,
        item_index=body.item_index,
        title=body.title,
    )
    asyncio.create_task(execute_download_job(job))
    return job.to_dict()


@app.get("/api/jobs/{job_id}", dependencies=[Depends(verify_access)])
async def api_get_job(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İndirme görevi bulunamadı veya süresi doldu.")
    return job.to_dict()


def _content_disposition_header(filename: str, inline: bool = False) -> str:
    disposition = "inline" if inline else "attachment"
    fallback = ascii_fallback_filename(filename)
    encoded = quote(filename, safe="")
    return f'{disposition}; filename="{fallback}"; filename*=UTF-8\'\'{encoded}'


@app.get("/api/files/{job_id}", dependencies=[Depends(verify_access)])
async def api_download_file(job_id: str, inline: bool = Query(default=False)) -> FileResponse:
    job = JOBS.get(job_id)
    if not job or job.status != "ready" or not job.file_path or not job.file_path.exists():
        raise HTTPException(status_code=404, detail="Dosya hazır değil veya süresi doldu.")

    headers = {
        "Content-Disposition": _content_disposition_header(job.download_filename, inline=inline),
        "X-VidDrop-Title": quote(job.title or "", safe=""),
        "Cache-Control": "private, max-age=300",
    }
    return FileResponse(
        path=str(job.file_path),
        media_type=job.content_type,
        headers=headers,
    )


def _cleanup_job_dir(job_id: str) -> None:
    job_dir = DOWNLOADS_DIR / job_id
    shutil.rmtree(job_dir, ignore_errors=True)
    JOBS.pop(job_id, None)


@app.api_route(
    "/api/shortcut/download",
    methods=["GET", "POST"],
    dependencies=[Depends(verify_access)],
)
async def api_shortcut_download(
    request: Request,
    url: str | None = Query(default=None),
    quality: str = Query(default="1080"),
    mode: str = Query(default="video"),
    ios_compat: bool = Query(default=True),
) -> Response:
    """Fast one-shot endpoint for Apple Shortcuts (Share Sheet -> Save to Photos).

    Uses direct 303 CDN redirect or zero-disk streaming whenever a ready iOS-compatible
    progressive MP4 exists (e.g. X, TikTok, Instagram), falling back to warm in-process
    yt-dlp + ffmpeg merge for DASH/HLS streams.
    """
    raw_url: Any = url or ""
    req_quality = quality
    req_mode = mode
    req_ios = ios_compat

    if request.method == "POST":
        ctype = (request.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
            try:
                payload = await request.json()
                if isinstance(payload, dict):
                    raw_url = payload.get("url") or payload.get("text") or raw_url
                    req_quality = str(payload.get("quality") or req_quality)
                    req_mode = str(payload.get("mode") or req_mode)
                    if "ios_compat" in payload:
                        req_ios = bool(payload["ios_compat"])
                elif isinstance(payload, (str, list)):
                    raw_url = payload
            except Exception:
                pass
        elif "application/x-www-form-urlencoded" in ctype or "multipart/form-data" in ctype:
            form = await request.form()
            raw_url = form.get("url") or raw_url
            req_quality = str(form.get("quality") or req_quality)
            req_mode = str(form.get("mode") or req_mode)
        else:
            raw_body = (await request.body()).decode("utf-8", errors="replace").strip()
            if raw_body and not raw_url:
                raw_url = raw_body

    try:
        clean_url = extract_url(raw_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # FAST PATH: Try direct CDN redirect or zero-disk streaming for progressive MP4
    fast = await resolve_fast_shortcut_stream(clean_url, quality=req_quality, mode=req_mode)
    if fast:
        if fast.can_redirect:
            # 303 See Other switches POST -> GET and lets iPhone download directly from edge CDN
            return RedirectResponse(url=fast.stream_url, status_code=303)

        # Zero-disk live streaming proxy (sends first byte immediately — prevents Shortcuts timeout!)
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=15.0, read=120.0, write=120.0, pool=15.0),
            follow_redirects=True,
            max_redirects=5,
        )
        try:
            req = client.build_request("GET", fast.stream_url, headers=fast.headers)
            upstream = await client.send(req, stream=True)
            if upstream.status_code == 200:
                resp_headers = {
                    "Content-Disposition": _content_disposition_header(fast.filename, inline=False),
                    "X-VidDrop-Platform": quote(fast.platform or "", safe=""),
                    "X-VidDrop-FastPath": "stream",
                }
                clen = upstream.headers.get("content-length")
                if clen and clen.isdigit():
                    resp_headers["Content-Length"] = clen

                async def _iter_stream():
                    try:
                        async for chunk in upstream.aiter_bytes(chunk_size=131072):
                            yield chunk
                    finally:
                        await upstream.aclose()
                        await client.aclose()

                return StreamingResponse(
                    _iter_stream(),
                    media_type=fast.content_type,
                    headers=resp_headers,
                )
            await upstream.aclose()
            await client.aclose()
        except Exception:
            await client.aclose()

    # FULL MERGE PATH (DASH / HLS / YouTube / Audio extraction)
    job = create_job(
        url=clean_url,
        mode=req_mode,
        quality=req_quality,
        ios_compat=req_ios,
    )
    finished = await execute_download_job(job)

    if finished.status != "ready" or not finished.file_path or not finished.file_path.exists():
        err = finished.error or "Video indirilemedi."
        _cleanup_job_dir(finished.job_id)
        raise HTTPException(status_code=422, detail=err)

    headers = {
        "Content-Disposition": _content_disposition_header(finished.download_filename, inline=False),
        "X-VidDrop-Platform": quote(finished.platform or "", safe=""),
    }
    return FileResponse(
        path=str(finished.file_path),
        media_type=finished.content_type,
        headers=headers,
        background=BackgroundTask(_cleanup_job_dir, finished.job_id),
    )


@app.post("/api/update-ytdlp", dependencies=[Depends(verify_access)])
async def api_update_ytdlp(body: UpdateYtdlpRequest | None = None) -> dict[str, Any]:
    nightly = bool(body.nightly) if body else False
    return await update_ytdlp(nightly=nightly)


@app.get("/api/cookies/status", dependencies=[Depends(verify_access)])
async def api_cookie_status() -> dict[str, Any]:
    st = get_cookie_status()
    return {
        "configured": st.configured,
        "source": st.source,
        "cookie_count": st.cookie_count,
        "domains": st.domains,
        "size_bytes": st.size_bytes,
    }


@app.post("/api/cookies", dependencies=[Depends(verify_access)])
async def api_upload_cookies(
    request: Request,
    file: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    content = ""
    if file is not None:
        raw = await file.read()
        if len(raw) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Cookie dosyası 2 MB'dan büyük olamaz.")
        content = raw.decode("utf-8", errors="replace")
    else:
        try:
            body = await request.json()
            content = str(body.get("content") or "")
        except Exception:
            raise HTTPException(status_code=400, detail="Cookie içeriği veya dosyası gönderilmedi.")

    try:
        st = save_uploaded_cookies(content)
        return {
            "ok": True,
            "configured": st.configured,
            "source": st.source,
            "cookie_count": st.cookie_count,
            "domains": st.domains,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cookies/encode-b64", dependencies=[Depends(verify_access)])
async def api_encode_cookies_b64(body: CookieTextRequest) -> dict[str, Any]:
    try:
        b64 = encode_cookies_b64(body.content)
        return {"ok": True, "b64": b64}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/cookies", dependencies=[Depends(verify_access)])
async def api_delete_cookies() -> dict[str, Any]:
    st = delete_uploaded_cookies()
    return {
        "ok": True,
        "configured": st.configured,
        "source": st.source,
        "cookie_count": st.cookie_count,
        "domains": st.domains,
    }


@app.get("/manifest.webmanifest")
async def manifest() -> FileResponse:
    return FileResponse(
        path=str(STATIC_DIR / "manifest.webmanifest"),
        media_type="application/manifest+json",
    )


@app.get("/sw.js")
async def service_worker() -> FileResponse:
    return FileResponse(
        path=str(STATIC_DIR / "sw.js"),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


@app.api_route("/", methods=["GET", "HEAD"])
async def index() -> FileResponse:
    return FileResponse(
        path=str(STATIC_DIR / "index.html"),
        media_type="text/html; charset=utf-8",
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
