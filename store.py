"""JSON-backed storage for the member register.

The register is a single UTF-8 JSON file so the organisation can back it
up, open it in any editor, or later swap it for a database. Writes are
atomic (temp file + replace) so a crash mid-save cannot corrupt records.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import date
from pathlib import Path
from typing import Callable, Optional

import membership as ms

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("NEXUS_DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "members.json"
_lock = threading.RLock()


# --------------------------------------------------------------------------
# One-time migration from the old single-token layout
# --------------------------------------------------------------------------

def _migrate_token_txt() -> None:
    token_file = DATA_DIR / "token.txt"
    if not token_file.exists():
        return
    token = token_file.read_text(encoding="utf-8").strip()
    if not token:
        return
    with _lock:
        db = _load()
        migrated = False
        for m in db["members"]:
            if m.get("member_id") == "NB-EL-2026-0001" and m.get("token") == token:
                old = dict(m.get("enrollment") or {})
                if old.get("semester") == ms.semester_for(date.today()).key and \
                        old.get("status") == "pending":
                    m["token"] = _new_token(db)
                    old["paid_amount"] = old.get("due_amount", ms.tier_fee(m.get("tier", "Elite")))
                    old["paid_on"] = date.today().isoformat()
                    old["method"] = "Bank transfer"
                    old["status"] = "active"
                    m["enrollment"] = old
                    migrated = True
        if migrated:
            _save(db)
            token_file.rename(token_file.with_suffix(".txt.migrated"))
    # If nothing matched, leave the file in place and let the user decide.


def _new_token(db: dict) -> str:
    import secrets
    existing = {m.get("token") for m in db["members"]}
    while True:
        t = secrets.token_urlsafe(12)
        if t not in existing:
            return t


# --------------------------------------------------------------------------
# Low-level load / save
# --------------------------------------------------------------------------

def _make_db() -> dict:
    today = date.today()
    db = {"version": 2, "members": []}
    joined = date(today.year, 1, 15)
    m1 = ms.enroll(
        db["members"],
        name="KEMI ADEYEMI",
        tier="Elite",
        email="kemi.adeyemi@example.com",
        phone="+254 700 000 001",
        today=joined,
        member_id=f"NB-EL-{today.year}-0001",
    )
    m1["token"] = "nb-demo-kemi-2026"  # stable so the sample card URL survives restarts
    ms.renew(m1, today=today, method="Bank transfer", reference="TRF-2026-0001")
    for name, tier, n in [
        ("DANIEL MUTUA", "Standard", 2),
        ("AISHA WANJIKU", "Premium", 3),
        ("BRIAN OKOTH", "Elite", 4),
        ("GRACE NJERI", "Standard", 5),
        ("PETER MWANGI", "Premium", 6),
    ]:
        ms.enroll(
            db["members"], name=name, tier=tier,
            email=name.lower().replace(" ", ".") + "@example.com",
            today=joined, member_id=f"NB-{ms.TIER_CODES[tier]}-{today.year}-{n:04d}",
        )
    return db


def _load() -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists():
        db = _make_db()
        _save(db)
        return db
    with DB_PATH.open("r", encoding="utf-8") as fh:
        db = json.load(fh)
    db.setdefault("members", [])
    return db


def _save(db: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(DATA_DIR), prefix="members.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(db, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, DB_PATH)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def init() -> None:
    """Create the register on first run (and run the legacy migration)."""
    with _lock:
        if not DB_PATH.exists():
            _load()
        _migrate_token_txt()


# --------------------------------------------------------------------------
# Public operations
# --------------------------------------------------------------------------

def list_members() -> list[dict]:
    with _lock:
        return [dict(m) for m in _load()["members"]]


def get_member(member_id: str) -> Optional[dict]:
    with _lock:
        for m in _load()["members"]:
            if m.get("member_id") == member_id:
                return m
        return None


def get_by_token(token: str) -> Optional[dict]:
    with _lock:
        for m in _load()["members"]:
            if m.get("token") == token:
                return m
        return None


def mutate(member_id: str, fn: Callable[[dict], None]) -> Optional[dict]:
    """Apply ``fn`` to a member inside the lock and persist."""
    with _lock:
        db = _load()
        for m in db["members"]:
            if m.get("member_id") == member_id:
                fn(m)
                _save(db)
                return m
        return None


def add_member(member: dict) -> dict:
    with _lock:
        db = _load()
        if any(m.get("member_id") == member["member_id"] for m in db["members"]):
            raise ValueError(f"Member ID {member['member_id']} already exists")
        if any(m.get("token") == member["token"] for m in db["members"]):
            raise ValueError("Token must be unique")
        db["members"].append(member)
        _save(db)
        return member


def enroll_new(**kwargs) -> dict:
    """Enroll a new member into the register, allocating an ID and token."""
    with _lock:
        db = _load()
        existing_tokens = {m.get("token") for m in db["members"]}
        if not kwargs.get("token"):
            while True:
                t = _new_token(db)
                if t not in existing_tokens:
                    kwargs["token"] = t
                    break
        elif kwargs["token"] in existing_tokens:
            raise ValueError("Token must be unique")
        member = ms.enroll(db["members"], **kwargs)
        _save(db)
        return member
