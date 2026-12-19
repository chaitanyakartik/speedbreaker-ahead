"""API Gateway HTTP API (payload v2) shim over sba.api.routes (STACK-LOCAL §3.4)."""
from __future__ import annotations

import base64
import json


def handler(event, context=None):
    from sba.api import routes

    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    query = event.get("queryStringParameters") or {}
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    # the caller's address for the Navigate rate limit: API Gateway's own sourceIp, never a client-sent header
    headers.pop(routes.CLIENT_IP_HEADER, None)
    ip = event.get("requestContext", {}).get("http", {}).get("sourceIp")
    if ip:
        headers[routes.CLIENT_IP_HEADER] = ip
    body = event.get("body")
    if body is not None and event.get("isBase64Encoded"):
        body = base64.b64decode(body)
    elif isinstance(body, str):
        body = body.encode()
    status, out_headers, out_body = routes.handle(method, path, query, headers, body)
    if isinstance(out_body, (dict, list)):
        out_body = json.dumps(out_body)
        out_headers = {"content-type": "application/json", **(out_headers or {})}
    if isinstance(out_body, bytes):
        return {"statusCode": status, "headers": out_headers or {}, "isBase64Encoded": True,
                "body": base64.b64encode(out_body).decode()}
    return {"statusCode": status, "headers": out_headers or {}, "body": out_body or ""}
