"""Lossless frame encoding at the API boundary, outside the browser sandbox."""

import base64
import io

from fastapi import Request, Response
from PIL import Image


def viewer_frame(result: dict) -> Response:
    with Image.open(io.BytesIO(base64.b64decode(result["png_base64"])), formats=["PNG"]) as image:
        output = io.BytesIO()
        image.save(output, format="WEBP", lossless=True, method=0)
    headers = {"Cache-Control": "no-store"}
    if result.get("scroll"):
        headers["X-Viewer-Scroll"] = ",".join(map(str, result["scroll"]))
    if point := result.get("cursor"):
        headers["X-Viewer-Cursor"] = f"{point['x']},{point['y']}"
    return Response(output.getvalue(), media_type="image/webp", headers=headers)


def wants_frame(request: Request) -> bool:
    return "image/webp" in (item.strip() for item in request.headers.get("accept", "").split(","))
