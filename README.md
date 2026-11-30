# PeerRide Campus: working prototype

A college-gated peer-to-peer scooter sharing app, built from the project deck
*"PeerRide Campus Pvt. Ltd."* (Design Thinking and Entrepreneurship).

**Stack:** Python 3.9+ · Flask · SQLite (built into Python) · plain HTML/CSS/JS.
No Node, no build step, no internet needed once Flask is installed.

## Run it on your computer

1. Install Python 3.9 or newer from https://www.python.org (on Windows, tick "Add Python to PATH").
2. Open a terminal in this folder (`peerride/`) and run:

**Windows (PowerShell / CMD)**
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

**macOS / Linux**
```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

3. Open **http://127.0.0.1:5000** in your browser.

The database (`peerride.db`) is created automatically with demo data on first run.
To reset everything, stop the app and delete `peerride.db`.

## Demo accounts (password for all: `demo1234`)

| College ID                 | Role                      |
|----------------------------|---------------------------|
| ADTU/1/2025-28/BBAO/001    | Demo rider                |
| ADTU/1/2024-27/BTCS/014    | Owner of 3 scooters       |
| ADTU/1/2025-28/BCOM/032    | Owner (incl. an EV)       |

You can also register a new account (use any ID like `ADTU/1/2025-28/BBAO/025`).
The DigiLocker step is simulated. The OTP is **123456**.

## How the deck maps to the app

| Deck (MVP slide)                    | In the app                                                   |
|-------------------------------------|--------------------------------------------------------------|
| College ID login                    | Register / sign in with college ID                           |
| DigiLocker KYC                      | `/kyc` consent + OTP step (mocked), required before anything else |
| List / discover scooters            | `/list` form and `/discover` with interactive campus map     |
| Owner sets price ₹30–80/hr          | Enforced on the listing form and server                      |
| Book & pay                          | `/scooters/<id>/checkout` (UPI / Card / Wallet, mocked)      |
| ₹20 micro-insurance every trip      | Added to every booking                                       |
| 20% platform commission             | Split stored per booking; owners see what they keep          |
| Basic ratings                       | 1–5 stars after a completed trip                             |
| Success measure (40 / 200 / 4.2)    | `/metrics` progress bars                                     |
| EV future scope                     | "Electric" tag + filter                                      |

Fare example: 3 hours at ₹40 = ₹120 ride + ₹20 insurance = **₹140 total**.
Platform commission = ₹24, owner receives ₹96.

## Project layout

```
app.py            routes, database, business rules
templates/        Jinja HTML pages
static/           style.css, app.js (no external fonts or CDNs)
test_flow.py      automated end-to-end check (python test_flow.py)
requirements.txt  just Flask
```

## What is simulated (matches "Limitations & next steps" in the deck)

* Payments: no gateway. The marked block in `checkout()` is where Razorpay goes.
* DigiLocker and insurance: mocked.
* Location: parking spots on a fixed campus map instead of live GPS.
  Edit `LOCATIONS` in `app.py` to match your own campus.

## Options

* Different port: `PORT=8000 python app.py` (Windows PowerShell: `$env:PORT=8000; python app.py`)
* Debug/auto-reload: `PEERRIDE_DEBUG=1 python app.py`
* Open on your phone (same Wi-Fi): this app binds to `127.0.0.1` for safety. To test on a phone,
  change `host="127.0.0.1"` to `host="0.0.0.0"` in the last line of `app.py`.
