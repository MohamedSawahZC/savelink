import os
import re
import shutil
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from app.guard import BadLink, RateLimiter, check_url, client_key
from app.media import Kind, TooLarge, fetch, probe

STATIC_DIR = Path(__file__).parent / "static"
WORKDIR_PREFIX = "savelink-"
MAX_CONCURRENT_DOWNLOADS = int(os.getenv("MAX_CONCURRENT_DOWNLOADS", "4"))
TRUST_PROXY = os.getenv("TRUST_PROXY") == "1"

app = FastAPI(title="SaveLink", docs_url=None, redoc_url=None)
download_limiter = RateLimiter(limit=10, window=60)
info_limiter = RateLimiter(limit=30, window=60)
download_slots = threading.BoundedSemaphore(MAX_CONCURRENT_DOWNLOADS)
active_clients: set[str] = set()
active_lock = threading.Lock()


class LinkIn(BaseModel):
    url: str


class RateLimited(Exception):
    pass


class Busy(Exception):
    pass


class OneAtATime(Exception):
    pass


ERRORS = {
    BadLink: (400, "bad_link"),
    TooLarge: (413, "too_large"),
    RateLimited: (429, "rate_limited"),
    OneAtATime: (429, "one_at_a_time"),
    Busy: (503, "busy"),
}


def _error_response(request: Request, error: Exception) -> JSONResponse:
    status, code = ERRORS[type(error)]
    return JSONResponse({"detail": str(error), "code": code}, status_code=status)


for error_type in ERRORS:
    app.add_exception_handler(error_type, _error_response)


def clean_stale_workdirs() -> None:
    for folder in Path(tempfile.gettempdir()).glob(f"{WORKDIR_PREFIX}*"):
        shutil.rmtree(folder, ignore_errors=True)


clean_stale_workdirs()


def _client(request: Request) -> str:
    # 1) Behind a trusted proxy, use the address the proxy itself saw
    if TRUST_PROXY:
        forwarded = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[-1]
        if forwarded.strip():
            return client_key(forwarded.strip())

    # 2) Otherwise use the socket peer
    return client_key(request.client.host if request.client else "unknown")


def _throttle(client: str, limiter: RateLimiter) -> None:
    if not limiter.allow(client):
        raise RateLimited("Too many requests. Wait a minute and try again.")


def _claim_download(client: str) -> None:
    # 1) Allow one running download per visitor
    with active_lock:
        if client in active_clients:
            raise OneAtATime("Finish your current download first")
        active_clients.add(client)

    # 2) Cap downloads running on the server at once
    if not download_slots.acquire(blocking=False):
        _release_download(client, holds_slot=False)
        raise Busy("The server is busy. Try again in a minute.")


def _release_download(client: str, holds_slot: bool = True) -> None:
    with active_lock:
        active_clients.discard(client)
    if holds_slot:
        download_slots.release()


def _finish(workdir: Path, client: str) -> None:
    shutil.rmtree(workdir, ignore_errors=True)
    _release_download(client)


@app.get("/api/locale")
def locale(request: Request) -> dict:
    country = request.headers.get("cf-ipcountry", "").upper()
    return {"country": country if re.fullmatch(r"[A-Z]{2}", country) and country != "XX" else None}


@app.post("/api/info")
def info(body: LinkIn, request: Request) -> dict:
    # 1) Throttle and validate the link
    _throttle(_client(request), info_limiter)
    url = check_url(body.url)

    # 2) Return what the page needs to show the choices
    return asdict(probe(url))


@app.get("/api/download")
def download(
    request: Request,
    url: str,
    kind: Kind = "video",
    height: int | None = None,
    token: str | None = Query(None, pattern=r"^[A-Za-z0-9]{1,32}$"),
) -> FileResponse:
    # 1) Throttle, validate the link and claim a download slot
    client = _client(request)
    _throttle(client, download_limiter)
    url = check_url(url)
    _claim_download(client)

    # 2) Download into a private temp folder, cleaning up on failure
    workdir = Path(tempfile.mkdtemp(prefix=WORKDIR_PREFIX))
    try:
        path = fetch(url, kind, height, workdir)
    except Exception:
        _finish(workdir, client)
        raise

    # 3) Send the file, flag it ready for the page, then clean up
    response = FileResponse(path, filename=path.name, background=BackgroundTask(_finish, workdir, client))
    if token:
        response.set_cookie("dl", token, max_age=60, samesite="strict")
    return response


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
