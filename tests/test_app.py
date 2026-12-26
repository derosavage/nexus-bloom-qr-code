"""End-to-end tests for Nexus Bloom digital membership cards.

Run:  python -m pytest -q      (needs: pip install -r requirements.txt pytest httpx)
"""
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

_tmp = tempfile.mkdtemp(prefix="nexus-test-")
os.environ["NEXUS_DATA_DIR"] = _tmp
os.environ["NEXUS_BASE_URL"] = "https://verify.nexusbloom.test"

import membership as ms  # noqa: E402
import store  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import app as appmod  # noqa: E402

client = TestClient(appmod.app)

ELITE_ID = f"NB-EL-{date.today().year}-0001"


def fresh_register():
    reg_dir = Path(_tmp) / "reg"
    if reg_dir.exists():
        for p in reg_dir.glob("*"):
            p.unlink()
    store.DATA_DIR = reg_dir
    store.DB_PATH = reg_dir / "members.json"
    store.init()


# ---------------------------------------------------------------------------
# Membership rules
# ---------------------------------------------------------------------------

def test_active_member_this_semester():
    m = {"member_id": "X", "name": "A", "tier": "Elite", "enrollment": {
        "semester": "2026-S2", "status": "active", "paid_on": "2026-08-20", "paid_amount": 2500}}
    st = ms.evaluate(m, today=date(2026, 12, 26))
    assert st["status"] == ms.ACTIVE
    assert st["renewed_this_semester"] is True
    assert st["payment_status"] == "PAID"
    assert st["valid_through"] == date(2026, 12, 31)
    assert st["card_valid_through"] == "31 DEC 2026"
    assert st["next_due"] == date(2027, 6, 30)


def test_unpaid_member_is_pending():
    m = {"member_id": "X", "name": "A", "tier": "Standard", "enrollment": {
        "semester": "2026-S2", "status": "pending", "paid_amount": 0}}
    st = ms.evaluate(m, today=date(2026, 12, 26))
    assert st["status"] == ms.PENDING
    assert st["renewed_this_semester"] is False
    assert st["payment_status"] == "PENDING"
    assert st["card_valid_through"] == "PENDING RENEWAL"
    assert st["due_amount"] == 1000
    assert st["next_due"] == date(2026, 12, 31)


def test_lapsed_payment_is_expired():
    m = {"member_id": "X", "name": "A", "tier": "Premium", "enrollment": {
        "semester": "2026-S1", "status": "active", "paid_on": "2026-02-01", "paid_amount": 1500}}
    st = ms.evaluate(m, today=date(2026, 12, 26))
    assert st["status"] == ms.EXPIRED
    assert st["renewed_this_semester"] is False
    assert st["payment_status"] == "PENDING"
    assert st["card_valid_through"] == "EXPIRED"
    assert st["past_due"] == 1500  # current semester fee is outstanding too


def test_unknown_member_not_in_register():
    assert ms.evaluate(None)["enrolled"] is False


def test_renew_moves_previous_enrollment_to_history():
    m = {"member_id": "X", "name": "A", "tier": "Standard", "enrollment": {
        "semester": "2026-S1", "status": "active", "paid_on": "2026-02-01",
        "paid_amount": 1000, "method": "M-Pesa"}, "history": []}
    ms.renew(m, today=date(2026, 8, 5), method="M-Pesa", reference="QK1")
    assert m["enrollment"]["semester"] == "2026-S2"
    assert m["enrollment"]["status"] == "active"
    assert len(m["history"]) == 1 and m["history"][0]["semester"] == "2026-S1"
    st = ms.evaluate(m, today=date(2026, 8, 6))
    assert st["status"] == ms.ACTIVE
    assert st["renewed_this_semester"] is True


def test_enroll_generates_unique_id_and_token():
    fresh_register()
    a = store.enroll_new(name="Test One", tier="Premium")
    b = store.enroll_new(name="Test Two", tier="Premium")
    assert a["member_id"] != b["member_id"]
    assert a["token"] != b["token"]
    assert a["member_id"].startswith("NB-PR-")
    assert ms.evaluate(a)["status"] == ms.PENDING


# ---------------------------------------------------------------------------
# HTTP flows
# ---------------------------------------------------------------------------

def test_dashboard_lists_members():
    fresh_register()
    r = client.get("/")
    assert r.status_code == 200
    assert "Member register" in r.text
    assert "KEMI ADEYEMI" in r.text


def test_card_page_renders_front_back_and_verify_url():
    fresh_register()
    r = client.get(f"/cards/{ELITE_ID}")
    assert r.status_code == 200
    html = r.text
    assert "KEMI ADEYEMI" in html
    assert "VALID THROUGH" in html
    assert "SCAN TO VERIFY" in html
    assert "WWW.NEXUSBLOOM.COM" in html
    assert "https://verify.nexusbloom.test/verify/" in html  # QR payload host
    assert "<svg" in html  # inline QR + brand marks


def test_unique_qr_per_member_and_qr_png():
    fresh_register()
    members = store.list_members()
    assert len({m["token"] for m in members}) == len(members)
    qr_a = client.get(f"/cards/{members[0]['member_id']}/qr.png")
    qr_b = client.get(f"/cards/{members[1]['member_id']}/qr.png")
    assert qr_a.status_code == 200 and qr_a.headers["content-type"] == "image/png"
    assert qr_a.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert qr_a.content != qr_b.content
    svg = client.get(f"/cards/{members[0]['member_id']}/qr.svg")
    assert svg.status_code == 200 and "<svg" in svg.text


def test_verify_shows_pending_then_active_after_payment():
    fresh_register()
    pending_member = next(m for m in store.list_members() if m["name"] == "DANIEL MUTUA")
    token = pending_member["token"]

    r = client.get(f"/verify/{token}")
    assert r.status_code == 200
    assert "Pending renewal" in r.text
    assert "RENEWAL PENDING" in r.text
    assert "payment pending" in r.text.lower() or "payment has not been received" in r.text

    r = client.post(f"/admin/member/{pending_member['member_id']}/renew",
                    data={"semester": ms.semester_for(date.today()).key, "method": "M-Pesa",
                          "reference": "QK999"}, follow_redirects=False)
    assert r.status_code == 303

    r = client.get(f"/verify/{token}")
    assert "Active" in r.text
    assert "SEMESTER PAYMENT RECEIVED" in r.text
    assert "QK999" not in r.text  # reference is internal, not shown publicly

    api = client.get(f"/api/verify/{token}").json()
    assert api["valid"] is True and api["status"] == "active"
    assert api["renewed_this_semester"] is True
    assert api["payment_status"] == "PAID"


def test_reverse_payment_returns_member_to_pending():
    fresh_register()
    elite = store.get_member(ELITE_ID)
    r = client.post(f"/admin/member/{ELITE_ID}/pending", follow_redirects=False)
    assert r.status_code == 303
    api = client.get(f"/api/verify/{elite['token']}").json()
    assert api["status"] == "pending"
    assert api["payment_status"] == "PENDING"


def test_enrol_member_form_creates_card_and_qr():
    fresh_register()
    r = client.post("/admin/new", data={"name": "ZURI KAMAU", "tier": "Premium",
                                        "email": "zuri@example.com", "phone": ""},
                    follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/cards/NB-PR-")
    member = next(m for m in store.list_members() if m["name"] == "ZURI KAMAU")
    assert member["tier"] == "Premium"
    card = client.get(r.headers["location"])
    assert card.status_code == 200 and "ZURI KAMAU" in card.text and "PENDING RENEWAL" in card.text


def test_verify_unknown_token_is_404_and_no_store():
    fresh_register()
    r = client.get("/verify/not-a-real-token")
    assert r.status_code == 404
    assert "Not recognised" in r.text
    assert "no-store" in r.headers.get("cache-control", "")
    # Ensure public page never leaks admin or payment reference fields
    ok = client.get(f"/verify/{store.get_member(ELITE_ID)['token']}")
    assert "QK" not in ok.text


def test_expired_member_can_be_detected():
    m = {"member_id": "NB-ST-2025-0099", "name": "OLD MEMBER", "tier": "Standard",
         "email": "", "phone": "", "joined": "2025-01-10", "token": "lapsed-token",
         "enrollment": {"semester": "2025-S2", "status": "active", "due_amount": 1000,
                        "paid_amount": 1000, "paid_on": "2025-08-01", "method": "M-Pesa",
                        "reference": "OLD1"}, "history": []}
    store.add_member(m)
    api = client.get("/api/verify/lapsed-token").json()
    assert api["status"] == "expired"
    assert api["payment_status"] == "PENDING"
    assert api["renewed_this_semester"] is False
    page = client.get("/verify/lapsed-token")
    assert "RENEWAL OVERDUE" in page.text
