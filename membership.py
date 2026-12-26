"""Nexus Bloom membership rules.

Semesters run Jan-Jun (S1) and Jul-Dec (S2). Membership is renewed per
semester through the semester payment. A member is:

* ACTIVE           - enrolled and the semester payment is received
* PENDING_RENEWAL  - enrolled, payment for the current semester not received
* EXPIRED          - payment on file lapsed in a previous semester
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

TIER_FEES_KES = {"Elite": 2500, "Premium": 1500, "Standard": 1000}
TIER_CODES = {"Elite": "EL", "Premium": "PR", "Standard": "ST"}

ACTIVE = "ACTIVE"
PENDING = "PENDING_RENEWAL"
EXPIRED = "EXPIRED"

STATUS_META = {
    ACTIVE: {
        "key": "active",
        "label": "Active",
        "headline": "SEMESTER PAYMENT RECEIVED",
        "summary": "This member has renewed their membership — the semester payment has been received.",
        "payment_status": "PAID",
    },
    PENDING: {
        "key": "pending",
        "label": "Pending renewal",
        "headline": "RENEWAL PENDING",
        "summary": "This member is enrolled in Nexus Bloom. The semester payment has not been received yet, so renewal is still pending.",
        "payment_status": "PENDING",
    },
    EXPIRED: {
        "key": "expired",
        "label": "Expired",
        "headline": "RENEWAL OVERDUE",
        "summary": "This member's last semester payment has lapsed. The payment for the current semester is outstanding, so renewal is pending.",
        "payment_status": "PENDING",
    },
}

_MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December"]


@dataclass(frozen=True)
class Semester:
    key: str      # e.g. "2026-S2"
    label: str    # e.g. "Jul–Dec 2026"
    start: date
    end: date

    def __str__(self) -> str:  # pragma: no cover - convenience
        return self.label


def semester_for(d: date) -> Semester:
    """The semester that contains date ``d``."""
    if d.month <= 6:
        return Semester(f"{d.year}-S1", f"Jan–Jun {d.year}",
                        date(d.year, 1, 1), date(d.year, 6, 30))
    return Semester(f"{d.year}-S2", f"Jul–Dec {d.year}",
                    date(d.year, 7, 1), date(d.year, 12, 31))


def semester_by_key(key: str) -> Semester:
    """Rebuild a Semester from its key, e.g. ``"2026-S2"``."""
    if not isinstance(key, str) or not re.fullmatch(r"\d{4}-S[12]", key):
        raise ValueError(f"Invalid semester key: {key!r}")
    year = int(key[:4])
    return semester_for(date(year, 1 if key.endswith("S1") else 7, 1))


def next_semester(sem: Semester) -> Semester:
    if sem.key.endswith("S1"):
        return semester_by_key(f"{sem.start.year}-S2")
    return semester_by_key(f"{sem.start.year + 1}-S1")


def parse_date(value: Any) -> Optional[date]:
    """Parse an ISO ``YYYY-MM-DD`` value (or a date) into a date."""
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def fmt_card_date(d: Any) -> str:
    """31 DEC 2026 — the style used on the printed card."""
    d = parse_date(d)
    return f"{d.day:02d} {_MONTHS[d.month - 1]} {d.year}" if d else ""


def fmt_long_date(d: Any) -> str:
    """31 December 2026 — the style used on the verification page."""
    d = parse_date(d)
    return f"{d.day} {_MONTHS_LONG[d.month - 1]} {d.year}" if d else ""


def fmt_kes(amount: Any) -> str:
    try:
        n = int(round(float(amount)))
    except (TypeError, ValueError):
        return "—"
    return f"KES {n:,}"


def tier_fee(tier: str) -> int:
    return TIER_FEES_KES.get(tier, TIER_FEES_KES["Standard"])


def evaluate(member: Optional[dict], today: Optional[date] = None) -> dict:
    """Work out a member's live membership standing as of ``today``.

    This is the single source of truth used by the card, the QR
    verification page and the admin register. A ``None`` or unknown
    member yields an ``enrolled: False`` result.
    """
    today = today or date.today()
    cur = semester_for(today)
    if not member:
        return {
            "enrolled": False,
            "checked_on": today,
            "current_semester": cur.key,
            "current_semester_label": cur.label,
            "status": None,
            "status_key": "unknown",
            "status_label": "Not recognised",
            "status_headline": "",
            "status_summary": "",
            "payment_status": None,
            "renewed_this_semester": False,
        }
    enr = dict(member.get("enrollment") or {})
    tier = (member.get("tier") or "Standard").strip()
    due = enr.get("due_amount")
    if due is None:
        due = tier_fee(tier)

    paid_sem: Optional[Semester] = None
    paid_through: Optional[date] = None
    if enr.get("status") == "active" and enr.get("semester"):
        try:
            paid_sem = semester_by_key(enr["semester"])
        except ValueError:
            paid_sem = None
        if paid_sem:
            paid_through = paid_sem.end

    if paid_through is not None and paid_through >= today:
        status = ACTIVE
    elif paid_through is not None:
        status = EXPIRED
    else:
        status = PENDING

    meta = STATUS_META[status]
    renewed_this_semester = status == ACTIVE and paid_through >= cur.end

    if status == ACTIVE:
        card_valid_through = fmt_card_date(paid_through)
        next_due = next_semester(paid_sem).end
    elif status == PENDING:
        card_valid_through = "PENDING RENEWAL"
        next_due = cur.end
    else:
        card_valid_through = "EXPIRED"
        next_due = cur.end

    return {
        "member_id": member.get("member_id"),
        "name": member.get("name"),
        "tier": tier,
        "tier_code": TIER_CODES.get(tier, "MB"),
        "enrolled": True,
        "joined": parse_date(member.get("joined")),

        "status": status,
        "status_key": meta["key"],
        "status_label": meta["label"],
        "status_headline": meta["headline"],
        "status_summary": meta["summary"],
        "payment_status": meta["payment_status"],

        "checked_on": today,
        "current_semester": cur.key,
        "current_semester_label": cur.label,
        "renewed_this_semester": renewed_this_semester,
        "semester_paid_for": paid_sem.label if paid_sem else None,
        "semester_paid_for_key": paid_sem.key if paid_sem else None,

        "paid_on": parse_date(enr.get("paid_on")),
        "paid_amount": enr.get("paid_amount") or 0,
        "due_amount": due,
        "past_due": 0 if status == ACTIVE else due,
        "payment_method": enr.get("method"),
        "payment_reference": enr.get("reference"),

        "paid_through": paid_through,
        "valid_through": paid_through if status == ACTIVE else None,
        "next_due": next_due,
        "card_valid_through": card_valid_through,

        "history": _history_view(member.get("history") or []),
    }


def _history_view(items: list) -> list[dict]:
    """Earlier semester payments with display-friendly labels."""
    out = []
    for h in items:
        key = h.get("semester")
        try:
            label = semester_by_key(key).label if key else ""
        except ValueError:
            label = str(key or "")
        out.append({**h, "semester_label": label,
                    "paid_on_fmt": fmt_card_date(h.get("paid_on"))})
    return out


def renew(member: dict, *, today: Optional[date] = None, amount: Optional[int] = None,
          method: str = "M-Pesa", reference: Optional[str] = None,
          semester_key: Optional[str] = None) -> dict:
    """Record a received semester payment and renew the membership.

    The previous enrollment is moved to ``history`` so the register keeps
    an audit trail of every semester paid and when.
    """
    today = today or date.today()
    sem = semester_by_key(semester_key) if semester_key else semester_for(today)
    old = dict(member.get("enrollment") or {})
    if (old.get("status") == "active" and old.get("paid_on")
            and old.get("semester") != sem.key):
        member.setdefault("history", []).append(old)
    due = tier_fee(member.get("tier") or "Standard")
    member["enrollment"] = {
        "semester": sem.key,
        "status": "active",
        "due_amount": due,
        "paid_amount": due if amount is None else amount,
        "paid_on": today.isoformat(),
        "method": method,
        "reference": reference,
    }
    return member["enrollment"]


def enroll(members: list, *, name: str, tier: str = "Standard", email: str = "",
           phone: str = "", today: Optional[date] = None, member_id: Optional[str] = None,
           token: Optional[str] = None) -> dict:
    """Create a new member record with a pending current-semester enrollment."""
    today = today or date.today()
    if tier not in TIER_FEES_KES:
        raise ValueError(f"Unknown tier {tier!r}; expected one of {', '.join(TIER_FEES_KES)}")
    name = (name or "").strip()
    if not name:
        raise ValueError("A member name is required")
    if not member_id:
        member_id = next_member_id(members, tier, today.year)
    if not token:
        token = secrets.token_urlsafe(12)
    member = {
        "member_id": member_id,
        "name": name,
        "tier": tier,
        "email": email.strip(),
        "phone": phone.strip(),
        "joined": today.isoformat(),
        "token": token,
        "enrollment": {
            "semester": semester_for(today).key,
            "status": "pending",
            "due_amount": tier_fee(tier),
            "paid_amount": 0,
            "paid_on": None,
            "method": None,
            "reference": None,
        },
        "history": [],
    }
    members.append(member)
    return member


def next_member_id(members: list, tier: str, year: int) -> str:
    """Next sequential member ID, e.g. NB-EL-2026-0004."""
    prefix = f"NB-{TIER_CODES.get(tier, 'MB')}-{year}-"
    highest = 0
    for m in members:
        mid = str(m.get("member_id") or "")
        if mid.startswith(prefix):
            try:
                highest = max(highest, int(mid[len(prefix):]))
            except ValueError:
                continue
    return f"{prefix}{highest + 1:04d}"
