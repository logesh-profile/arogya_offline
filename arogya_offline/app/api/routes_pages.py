"""Static HTML page, PWA manifest, and Service Worker routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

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
def monitor_page():
    return FileResponse(settings.static_dir / "monitor.html")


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
