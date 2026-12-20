"""Static HTML page, PWA manifest, and Service Worker routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.api.dependencies import is_local_request
from app.config import settings

router = APIRouter(tags=["pages"])


@router.get("/")
def home_page():
    return FileResponse(settings.static_dir / "index.html")


@router.get("/login")
def login_page():
    return FileResponse(settings.static_dir / "login.html")


@router.get("/analytics")
def analytics_page():
    return FileResponse(settings.static_dir / "analytics.html")


@router.get("/monitor")
def monitor_page(request: Request):
    if settings.lan_mode and not is_local_request(request):
        raise HTTPException(status_code=403, detail="Monitor dashboard is restricted to localhost.")
    return FileResponse(settings.static_dir / "monitor.html")


@router.get("/clinician")
def clinician_page():
    return FileResponse(settings.static_dir / "clinician.html")


@router.get("/manifest.json")
def pwa_manifest():
    return FileResponse(settings.static_dir / "manifest.json", media_type="application/manifest+json")


@router.get("/sw.js")
def service_worker():
    return FileResponse(
        settings.static_dir / "sw.js",
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        },
    )
