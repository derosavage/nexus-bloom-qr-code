"""FastAPI app for Nexus Bloom digital membership cards.

Routes
------
GET  /                                   member register (dashboard)
GET  /admin/new                          enrol a member
POST /admin/new                          create member -> redirect to card
GET  /admin/member/<member_id>           member detail + payment actions
POST /admin/member/<member_id>/renew     record received semester payment
POST /admin/member/<member_id>/pending   reset enrollment to pending
GET  /cards/<member_id>                  printable front + back card page
GET  /cards/<member_id>/qr.png           QR PNG (for print/export)
GET  /cards/<member_id>/qr.svg           QR SVG
GET  /verify/<token>                     PUBLIC: scanned QR lands here
GET  /health                             liveness check

Run:  uvicorn app:app --host 0.0.0.0 --port 5050
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import membership as ms
import qr as qrlib
import store

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["kes"] = ms.fmt_kes
templates.env.filters["carddate"] = ms.fmt_card_date
templates.env.filters["longdate"] = ms.fmt_long_date

app = FastAPI(title="Nexus Bloom Digital Membership Cards", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

store.init()

DEFAULT_BASE_URL = qrlib.DEFAULT_BASE_URL


def _render(request: Request, template: str, context: Optional[dict] = None,
            status_code: int = 200, headers: Optional[dict] = None):
    """Render a template on both old and new Starlette signatures."""
    ctx = dict(context or {})
    try:
        return templates.TemplateResponse(
            request, template, ctx, status_code=status_code, headers=headers)
    except TypeError:  # Starlette < 0.29
        ctx["request"] = request
        return templates.TemplateResponse(
            template, ctx, status_code=status_code, headers=headers)


def _base(request: Request) -> str:
    return os.environ.get("NEXUS_BASE_URL") or request.host_url.rstrip("/")


def _card_context(request: Request, member: dict) -> dict:
    st = ms.evaluate(member)
    base = _base(request)
    return {
        "m": member,
        "st": st,
        "verify_url": qrlib.verify_url(member["token"], base),
        "qr_svg": qrlib.qr_svg_str(member["token"], scale=5, border=2, dark="#000000",
                                   light="#ffffff", base=base),
    }


# ---------------------------------------------------------------------------
# Dashboard (member register)
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, q: str = "", status: str = ""):
    rows = []
    counts = {ms.ACTIVE: 0, ms.PENDING: 0, ms.EXPIRED: 0}
    term = (q or "").strip().lower()
    for m in store.list_members():
        st = ms.evaluate(m)
        counts[st["status"]] += 1
        if term and term not in m["name"].lower() and term not in m["member_id"].lower():
            continue
        if status and st["status_key"] != status:
            continue
        rows.append({"m": m, "st": st})
    rows.sort(key=lambda r: (r["st"]["status"] != ms.ACTIVE, r["m"]["member_id"]))
    return _render(request, "dashboard.html", {
        "rows": rows, "counts": counts, "total": sum(counts.values()),
        "q": q, "status": status, "today": date.today(),
        "base_url": _base(request),
    })


@app.get("/admin/new", response_class=HTMLResponse)
def admin_new_form(request: Request):
    return _render(request, "new_member.html", {"today": date.today()})


@app.post("/admin/new")
def admin_new(
    name: str = Form(...),
    tier: str = Form("Standard"),
    email: str = Form(""),
    phone: str = Form(""),
    today: str = Form(""),
    renew_now: str = Form(""),
):
    try:
        when = date.fromisoformat(today) if today else date.today()
        member = store.enroll_new(name=name, tier=tier, email=email, phone=phone, today=when)
        if renew_now:
            store.mutate(member["member_id"], lambda m: ms.renew(m, today=date.today()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(url=f"/cards/{member['member_id']}", status_code=303)


# ---------------------------------------------------------------------------
# Member detail
# ---------------------------------------------------------------------------

@app.get("/admin/member/{member_id}", response_class=HTMLResponse)
def member_detail(request: Request, member_id: str):
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    return _render(request, "member.html", {
        "m": member, "st": ms.evaluate(member),
        "verify_url": qrlib.verify_url(member["token"], _base(request)),
        "semesters": _upcoming_semesters(), "today": date.today(),
    })


@app.post("/admin/member/{member_id}/renew")
def member_renew(member_id: str, semester: str = Form(""), method: str = Form("M-Pesa"),
                 reference: str = Form(""), paid_on: str = Form("")):
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    try:
        when = date.fromisoformat(paid_on) if paid_on else date.today()
        sem = semester or ms.semester_for(when).key
        ms.semester_by_key(sem)  # validate
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    store.mutate(member_id, lambda m: ms.renew(
        m, today=when, method=method, reference=reference or None, semester_key=sem))
    return RedirectResponse(url=f"/admin/member/{member_id}#payment", status_code=303)


@app.post("/admin/member/{member_id}/pending")
def member_pending(member_id: str):
    """Reverse a recorded payment: return the member to pending renewal."""
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    def _undo(m: dict):
        enr = dict(m.get("enrollment") or {})
        enr.update({"status": "pending", "paid_on": None, "paid_amount": 0,
                    "method": None, "reference": None})
        m["enrollment"] = enr

    store.mutate(member_id, _undo)
    return RedirectResponse(url=f"/admin/member/{member_id}#payment", status_code=303)


def _upcoming_semesters() -> list[dict]:
    out = []
    today = date.today()
    cur = ms.semester_for(today)
    out.append({"key": cur.key, "label": cur.label, "current": True})
    nxt = ms.next_semester(cur)
    out.append({"key": nxt.key, "label": nxt.label, "current": False})
    prev = ms.semester_by_key(f"{cur.start.year}-S1") if cur.key.endswith("S2") else None
    if prev:
        out.append({"key": prev.key, "label": prev.label, "current": False})
    return out


# ---------------------------------------------------------------------------
# Printable card page + QR endpoints
# ---------------------------------------------------------------------------

@app.get("/cards/{member_id}", response_class=HTMLResponse)
def card_page(request: Request, member_id: str, print: str = ""):
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    ctx = _card_context(request, member)
    ctx["auto_print"] = bool(print)
    return _render(request, "card.html", ctx)


@app.get("/cards/{member_id}/qr.png")
def card_qr_png(request: Request, member_id: str, scale: int = 10):
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    return Response(content=qrlib.qr_png_bytes(member["token"], scale=scale, base=_base(request)),
                    media_type="image/png")


@app.get("/cards/{member_id}/qr.svg")
def card_qr_svg(request: Request, member_id: str):
    member = store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    return Response(content=qrlib.qr_svg_str(member["token"], scale=4, border=2,
                                             title=f"{member['name']} — verify membership",
                                             base=_base(request)),
                    media_type="image/svg+xml")


# ---------------------------------------------------------------------------
# Public verification page (where the QR points)
# ---------------------------------------------------------------------------

@app.get("/verify/{token}", response_class=HTMLResponse)
def verify(request: Request, token: str):
    member = store.get_by_token(token)
    resp_headers = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}
    if not member:
        return _render(request, "verify_invalid.html", {"token": token},
                       status_code=404, headers=resp_headers)
    st = ms.evaluate(member)
    return _render(request, "verify.html",
                   {"m": member, "st": st, "checked_on": st["checked_on"]},
                   headers=resp_headers)


# ---------------------------------------------------------------------------
# Machine-readable status + health
# ---------------------------------------------------------------------------

@app.get("/api/verify/{token}")
def api_verify(token: str):
    """Optional JSON endpoint for kiosks / scanners that read the QR."""
    member = store.get_by_token(token)
    if not member:
        return JSONResponse({"valid": False, "error": "unknown token"}, status_code=404)
    st = ms.evaluate(member)
    return JSONResponse({
        "valid": True,
        "member_id": st["member_id"],
        "name": st["name"],
        "tier": st["tier"],
        "status": st["status_key"],
        "status_label": st["status_label"],
        "payment_status": st["payment_status"],
        "renewed_this_semester": st["renewed_this_semester"],
        "current_semester": st["current_semester_label"],
        "semester_paid_for": st["semester_paid_for"],
        "paid_on": st["paid_on"].isoformat() if st["paid_on"] else None,
        "valid_through": st["valid_through"].isoformat() if st["valid_through"] else None,
        "next_due": st["next_due"].isoformat() if st["next_due"] else None,
        "checked_on": st["checked_on"].isoformat(),
    })


@app.get("/health")
def health():
    return {"ok": True, "members": len(store.list_members())}


if __name__ == "__main__":  # pragma: no cover
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=int(os.environ.get("PORT", "5050")))
