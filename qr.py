"""QR code rendering (SVG, PNG) and URL helpers.

QR payloads are opaque verification URLs of the form
    <BASE_URL>/verify/<unique-token>
Each token belongs to exactly one member; the verification page resolves
the token to the member's live record.
"""
from __future__ import annotations

import io
import os
from typing import Optional

import segno

DEFAULT_BASE_URL = "http://localhost:5050"


def base_url() -> str:
    return (os.environ.get("NEXUS_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def verify_url(token: str, base: Optional[str] = None) -> str:
    return f"{(base or base_url()).rstrip('/')}/verify/{token}"


def _host_base(request) -> str:
    """Best public base URL for a live request."""
    override = os.environ.get("NEXUS_BASE_URL")
    if override:
        return override.rstrip("/")
    return request.host_url.rstrip("/")


def qr_for(token: str, base: Optional[str] = None, err: str = "m"):
    """Return a segno QR object encoding the member's verification URL.

    ``err='m'`` keeps it readable after the card's white quiet zone is
    printed, while still being dense enough for a compact card block.
    """
    url = verify_url(token, base)
    return segno.make(url, error=err, micro=False)


def qr_data_uri(token: str, request=None, scale: int = 6) -> str:
    """Data URI for an <img> tag."""
    qr = qr_for(token)
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=scale, border=4, dark="#000000", light="#ffffff")
    import base64
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def qr_png_bytes(token: str, scale: int = 8, base: Optional[str] = None) -> bytes:
    qr = qr_for(token, base=base)
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=scale, border=4, dark="#000000", light="#ffffff")
    return buf.getvalue()


def qr_svg_str(token: str, scale: int = 4, border: int = 2, dark: str = "#000000",
               light: str = "#ffffff", title: Optional[str] = None,
               base: Optional[str] = None) -> str:
    """SVG markup for embedding directly into a card."""
    qr = qr_for(token, base=base)
    buf = io.BytesIO()
    kwargs = dict(kind="svg", scale=scale, border=border, dark=dark, light=light,
                  xmldecl=False, svgns=True)
    if title:
        kwargs["title"] = title
    try:
        qr.save(buf, **kwargs)
    except TypeError:
        kwargs.pop("title", None)
        qr.save(buf, **kwargs)
    return buf.getvalue().decode("utf-8")
