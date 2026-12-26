# Nexus Bloom — Digital Membership Cards with unique QR verification

Each member gets a two-sided digital membership card. The **QR code on the back is unique to that member** and resolves to a live verification page that reads their record and reports whether the **semester payment has been received (Active)** or is **still pending**.

## Quick start

```powershell
cd C:\Users\Administrator\nexusbloom-cards
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
# open http://localhost:5050
```

The first run creates `data/members.json` with a small demo register:

| Member | ID | Standing |
|---|---|---|
| KEMI ADEYEMI | NB-EL-2026-0001 | Active — paid this semester |
| DANIEL MUTUA … | NB-ST-2026-0002 … | Pending renewal |

## How the QR works

1. Every member record has a `token` (random, URL-safe, unique — `secrets.token_urlsafe(12)`).
2. The QR encodes exactly one URL: `https://<your-host>/verify/<token>`.
3. Scanning it opens the **public verification page** (`/verify/<token>`), which calls `membership.evaluate()` on the member's record at scan time:
   - **ACTIVE** — semester payment received; shows paid amount, date, semester covered, valid-through date, next renewal due.
   - **PENDING_RENEWAL** — no payment recorded for the current semester; shows amount due and the due date.
   - **EXPIRED** — last payment was for an earlier semester; shows what was last paid and that renewal is overdue.
4. Recording (or reversing) a payment in the register changes what the same QR shows immediately — **the QR itself never changes**. If a member loses their phone, the printed card keeps working.

Semesters follow the university calendar: `Jan–Jun` (S1) and `Jul–Dec` (S2). Membership is renewed per semester.

## Setting the public URL (important for real QR codes)

QR codes must contain a URL a phone on any network can open, not `localhost`. Start the server with your public HTTPS origin:

```powershell
$env:NEXUS_BASE_URL = "https://cards.nexusbloom.com"
python run.py
```

Deploy behind any HTTPS host (Render, Railway, Fly, a VPS with Caddy/Nginx, …). The token is the only secret needed to view a member's status — it grants no admin rights.

## Pages

| URL | What it is |
|---|---|
| `/` | Member register — search, filter, counts, standing per member |
| `/admin/new` | Enrol a member (allocates ID + unique token; optional "payment received") |
| `/admin/member/<id>` | Member record — record semester payment / reverse it, view history, QR + link |
| `/cards/<id>` | Printable front & back card (A4 landscape, 2 cards per page) |
| `/cards/<id>/qr.png` · `qr.svg` | Download the member's unique QR |
| `/verify/<token>` | **Public** page the QR opens — live payment status |
| `/api/verify/<token>` | JSON status for kiosks/scanners |
| `/health` | Liveness |

## Admin flows

- **Record a payment** → member becomes Active; QR page flips to "Semester payment received".
- **Reverse payment** → member returns to Pending renewal; QR page flips back.
- **Payment history** keeps each earlier semester's payment for audit.
- The verification page never exposes admin fields (email, phone, payment reference).

## Project layout

```
nexusbloom-cards/
├── app.py            FastAPI routes (admin + public verify + QR)
├── membership.py     Semester rules, status evaluation, enroll/renew (pure logic)
├── store.py          Atomic JSON register (data/members.json)
├── qr.py             Unique QR payloads + SVG/PNG rendering (segno)
├── run.py            Launcher
├── templates/        base, dashboard, new_member, member, card, verify, verify_invalid, _brand (inline SVG logo/icons)
├── static/cards.css  Card design (1060×640px, CR80 ratio) + admin styling
└── tests/test_app.py End-to-end tests
```

## Tests

```powershell
python -m pytest -q
```

## Notes

- The card artwork is reproducible HTML/CSS at CR80 aspect ratio (85.5 × 54 mm); print from the card page (`Print card`) for two cards on one A4 landscape sheet, or export the QR as PNG/SVG for a print shop.
- Data lives in `data/members.json`; back it up by copying that file. Set `NEXUS_DATA_DIR` to relocate it (used by tests).
- To change semester windows or fees, edit `membership.py` (`semester_for`, `TIER_FEES_KES`).
