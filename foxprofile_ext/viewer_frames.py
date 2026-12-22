"""Forward browser-encoded Viewer frames without re-encoding them."""

import base64

from fastapi import Request, Response


def viewer_frame(result: dict) -> Response:
    frame = base64.b64decode(result["webp_base64"], validate=True)
    if frame[:4] != b"RIFF" or frame[8:12] != b"WEBP":
        raise ValueError("Invalid Viewer frame")
    headers = {"Cache-Control": "no-store"}
    if result.get("scroll"):
        headers["X-Viewer-Scroll"] = ",".join(map(str, result["scroll"]))
    if point := result.get("cursor"):
        headers["X-Viewer-Cursor"] = f"{point['x']},{point['y']}"
    return Response(frame, media_type="image/webp", headers=headers)


def wants_frame(request: Request) -> bool:
    return "image/webp" in (item.strip() for item in request.headers.get("accept", "").split(","))
