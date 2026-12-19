"""FastAPI shell over sba.api.routes (laptop only). Run: `make api` (uvicorn sba.api.local_server:app).

One catch-all route forwards `/v1/*` to routes.handle; `/packs/*` and `/voice/*` are served from
`$SBA_DATA_DIR/public/` (looked up per request, so the data dir is never fixed at import time)."""
from __future__ import annotations

import mimetypes

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from sba.api import routes

mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("audio/mpeg", ".mp3")

app = FastAPI(title="Speed-Breaker Ahead local API", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "PUT", "POST", "OPTIONS"],
                   allow_headers=["content-type", "x-sba-passcode", "authorization", "ngrok-skip-browser-warning"],
                   max_age=600)


@app.api_route("/{path:path}", methods=["GET", "HEAD", "PUT", "POST", "DELETE", "PATCH"])
async def catch_all(path: str, request: Request):
    p = "/" + path
    if p.startswith(("/packs/", "/voice/")) and request.method in ("GET", "HEAD"):
        f = routes.public_file(p)
        if f is None:
            return Response(b'{"error":{"code":"not_found","message":"no such file"}}', status_code=404,
                            media_type="application/json")
        headers = {"cache-control": "no-cache"} if f.name == "latest.json" or f.name == "manifest.json" else {}
        return FileResponse(f, headers=headers)
    body = await request.body()
    hdrs = {k: v for k, v in request.headers.items() if k.lower() != routes.CLIENT_IP_HEADER}
    if request.client:  # the connection's address for the Navigate rate limit, never a client-sent header
        hdrs[routes.CLIENT_IP_HEADER] = request.client.host
    status, headers, out = await run_in_threadpool(routes.handle, request.method if request.method != "HEAD" else "GET", p,
                                         dict(request.query_params), hdrs, body)
    return Response(out, status_code=status, headers={k: v for k, v in headers.items() if k != "content-type"},
                    media_type=headers.get("content-type"))
