"""
PeerRide Campus - college-gated peer-to-peer scooter sharing (MVP prototype)

Run:   python app.py        then open  http://127.0.0.1:5000

Business rules taken from the project deck:
  * Access only for verified students (College ID login + DigiLocker KYC, mocked here)
  * Owners set an hourly rate between Rs 30 and Rs 80
  * Platform commission = 20% of the ride fare (deducted from the owner's share)
  * Rs 20 fixed micro-insurance on every trip (paid by the rider)
  * Basic 1-5 star ratings
  * MVP success measure: >= 40 listings, >= 200 trips, >= 4.2 avg rating
"""
import os
import re
import secrets
import sqlite3
from datetime import datetime
from functools import wraps

from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "peerride.db")
SECRET_PATH = os.path.join(BASE_DIR, ".secret_key")

# ---- business constants (from the deck) -----------------------------------
COMMISSION_RATE = 0.20
INSURANCE_FEE = 20
MIN_RATE, MAX_RATE = 30, 80
MAX_HOURS = 8
DEMO_OTP = "123456"  # stand-in for the DigiLocker OTP / consent step
PAYMENT_METHODS = ["UPI", "Debit / Credit Card", "Campus Wallet"]
TARGETS = {"listings": 40, "trips": 200, "rating": 4.2}

# Campus map: name -> (x, y) on a 600x380 canvas (see templates/_map.html)
LOCATIONS = {
    "Main Gate": (80, 190),
    "Academic Block": (300, 70),
    "Library": (450, 130),
    "Canteen": (190, 250),
    "Hostel A": (130, 330),
    "Hostel B": (470, 330),
    "Sports Complex": (520, 50),
}

COLLEGE_ID_RE = re.compile(r"^[A-Za-z0-9]+(?:[/\-][A-Za-z0-9]+){2,}$")

app = Flask(__name__)


def _load_secret():
    if os.path.exists(SECRET_PATH):
        with open(SECRET_PATH) as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(SECRET_PATH, "w") as f:
        f.write(key)
    return key


app.secret_key = os.environ.get("PEERRIDE_SECRET") or _load_secret()

# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    college_id TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    kyc_verified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scooters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    model TEXT NOT NULL,
    plate TEXT NOT NULL,
    rate INTEGER NOT NULL,
    location TEXT NOT NULL,
    notes TEXT DEFAULT '',
    is_ev INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'available',   -- available | booked | paused
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scooter_id INTEGER NOT NULL REFERENCES scooters(id),
    rider_id INTEGER NOT NULL REFERENCES users(id),
    hours INTEGER NOT NULL,
    rate INTEGER NOT NULL,
    subtotal INTEGER NOT NULL,
    insurance INTEGER NOT NULL,
    commission INTEGER NOT NULL,
    owner_earning INTEGER NOT NULL,
    total INTEGER NOT NULL,
    payment_method TEXT NOT NULL,
    txn_ref TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed',   -- confirmed | active | completed | cancelled
    created_at TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT
);
CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL UNIQUE REFERENCES bookings(id),
    scooter_id INTEGER NOT NULL REFERENCES scooters(id),
    rater_id INTEGER NOT NULL REFERENCES users(id),
    stars INTEGER NOT NULL,
    comment TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    if one:
        return rows[0] if rows else None
    return rows


def fare(rate, hours):
    """Fare split exactly as in the business model slide."""
    subtotal = rate * hours
    commission = round(subtotal * COMMISSION_RATE)
    return {
        "rate": rate,
        "hours": hours,
        "subtotal": subtotal,
        "insurance": INSURANCE_FEE,
        "commission": commission,
        "owner_earning": subtotal - commission,
        "total": subtotal + INSURANCE_FEE,
    }


def init_db(seed=True):
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    fresh = db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    if fresh and seed:
        seed_demo_data(db)
    db.commit()
    db.close()


def seed_demo_data(db):
    """A few verified students and scooters so the app isn't empty on first run."""
    pw = generate_password_hash("demo1234")
    users = [
        ("Demo Rider", "ADTU/1/2025-28/BBAO/001"),
        ("Aarav Sharma", "ADTU/1/2024-27/BTCS/014"),
        ("Meera Das", "ADTU/1/2025-28/BCOM/032"),
        ("Rohan Baruah", "ADTU/1/2023-26/BBAO/008"),
    ]
    for name, cid in users:
        db.execute("INSERT INTO users (name, college_id, password_hash, kyc_verified, created_at)"
                   " VALUES (?,?,?,1,?)", (name, cid, pw, now()))
    scooters = [
        (2, "Honda Activa 6G", "AS01 AB 1234", 40, "Hostel A", "Helmet included. Full tank.", 0),
        (2, "TVS Jupiter", "AS01 CD 5678", 45, "Library", "Smooth ride, good for short hops.", 0),
        (3, "Ather 450S (EV)", "AS01 EF 9012", 70, "Hostel B", "Electric, ~90 km range. Charged nightly.", 1),
        (3, "Suzuki Access 125", "AS01 GH 3456", 50, "Canteen", "Two helmets available.", 0),
        (4, "Hero Maestro Edge", "AS01 JK 7890", 35, "Main Gate", "Basic, reliable. Please return by 9 pm.", 0),
        (4, "Honda Dio", "AS01 LM 2468", 38, "Academic Block", "Light and easy to handle.", 0),
        (2, "Ola S1 (EV)", "AS01 NP 1357", 65, "Sports Complex", "Electric. Quiet and quick.", 1),
    ]
    for owner, model, plate, rate, loc, notes, ev in scooters:
        db.execute("INSERT INTO scooters (owner_id, model, plate, rate, location, notes, is_ev, created_at)"
                   " VALUES (?,?,?,?,?,?,?,?)", (owner, model, plate, rate, loc, notes, ev, now()))
    # a few completed, rated trips so ratings/metrics have something to show
    history = [(1, 1, 2, 5), (2, 1, 1, 4), (3, 1, 2, 5), (4, 1, 3, 4), (5, 1, 1, 5), (6, 1, 2, 4)]
    for sid, rider, hours, stars in history:
        rate = db.execute("SELECT rate FROM scooters WHERE id=?", (sid,)).fetchone()[0]
        f = fare(rate, hours)
        cur = db.execute(
            "INSERT INTO bookings (scooter_id, rider_id, hours, rate, subtotal, insurance, commission,"
            " owner_earning, total, payment_method, txn_ref, status, created_at, started_at, ended_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?, 'completed', ?,?,?)",
            (sid, rider, hours, rate, f["subtotal"], f["insurance"], f["commission"], f["owner_earning"],
             f["total"], "UPI", "PR" + secrets.token_hex(4).upper(), now(), now(), now()))
        db.execute("INSERT INTO ratings (booking_id, scooter_id, rater_id, stars, comment, created_at)"
                   " VALUES (?,?,?,?,?,?)", (cur.lastrowid, sid, rider, stars, "", now()))


# --------------------------------------------------------------------------
# Auth helpers + CSRF
# --------------------------------------------------------------------------
@app.before_request
def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        g.user = query("SELECT * FROM users WHERE id=?", (uid,), one=True)
        if g.user is None:
            session.clear()


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "Invalid or missing form token. Go back, refresh the page and try again.")


app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals.update(
    INSURANCE_FEE=INSURANCE_FEE, MIN_RATE=MIN_RATE, MAX_RATE=MAX_RATE, MAX_HOURS=MAX_HOURS,
    COMMISSION_PCT=int(COMMISSION_RATE * 100), LOCATIONS=LOCATIONS)


@app.template_filter("stars")
def stars_filter(value):
    if not value:
        return "No ratings yet"
    full = int(round(value))
    return "★" * full + "☆" * (5 - full) + f"  {value:.1f}"


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            flash("Please sign in with your college ID first.", "info")
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


def kyc_required(view):
    @wraps(view)
    @login_required
    def wrapped(*a, **kw):
        if not g.user["kyc_verified"]:
            flash("Complete DigiLocker verification to continue.", "info")
            return redirect(url_for("kyc"))
        return view(*a, **kw)
    return wrapped


# --------------------------------------------------------------------------
# Queries
# --------------------------------------------------------------------------
SCOOTER_SELECT = """
SELECT s.*, u.name AS owner_name,
  (SELECT ROUND(AVG(stars), 1) FROM ratings r WHERE r.scooter_id = s.id) AS avg_rating,
  (SELECT COUNT(*) FROM ratings r WHERE r.scooter_id = s.id) AS rating_count,
  (SELECT COUNT(*) FROM bookings b WHERE b.scooter_id = s.id AND b.status = 'completed') AS trips
FROM scooters s JOIN users u ON u.id = s.owner_id
"""


def get_scooter(scooter_id):
    s = query(SCOOTER_SELECT + " WHERE s.id = ?", (scooter_id,), one=True)
    if s is None:
        abort(404)
    return s


# --------------------------------------------------------------------------
# Routes: public + auth
# --------------------------------------------------------------------------
@app.route("/")
def index():
    stats = {
        "listings": query("SELECT COUNT(*) c FROM scooters", one=True)["c"],
        "trips": query("SELECT COUNT(*) c FROM bookings WHERE status='completed'", one=True)["c"],
        "students": query("SELECT COUNT(*) c FROM users WHERE kyc_verified=1", one=True)["c"],
    }
    counts = {r["location"]: r["c"] for r in query(
        "SELECT location, COUNT(*) c FROM scooters WHERE status='available' GROUP BY location")}
    return render_template("landing.html", stats=stats, counts=counts)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        college_id = request.form.get("college_id", "").strip().upper()
        password = request.form.get("password", "")
        errors = []
        if len(name) < 2:
            errors.append("Please enter your full name.")
        if not COLLEGE_ID_RE.match(college_id):
            errors.append("College ID looks invalid. Example: ADTU/1/2025-28/BBAO/025")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters.")
        if not errors and query("SELECT 1 FROM users WHERE college_id=?", (college_id,), one=True):
            errors.append("That college ID is already registered. Try signing in.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("register.html", name=name, college_id=college_id)
        db = get_db()
        cur = db.execute("INSERT INTO users (name, college_id, password_hash, created_at) VALUES (?,?,?,?)",
                         (name, college_id, generate_password_hash(password), now()))
        db.commit()
        session.clear()
        session["uid"] = cur.lastrowid
        flash("Account created. One last step: verify with DigiLocker.", "success")
        return redirect(url_for("kyc"))
    return render_template("register.html", name="", college_id="")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        college_id = request.form.get("college_id", "").strip().upper()
        password = request.form.get("password", "")
        user = query("SELECT * FROM users WHERE college_id=?", (college_id,), one=True)
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["uid"] = user["id"]
            nxt = request.args.get("next", "")
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = url_for("discover")
            return redirect(nxt)
        flash("College ID or password is incorrect.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You've been signed out.", "info")
    return redirect(url_for("index"))


@app.route("/kyc", methods=["GET", "POST"])
@login_required
def kyc():
    if g.user["kyc_verified"]:
        return redirect(url_for("discover"))
    if request.method == "POST":
        if not request.form.get("consent"):
            flash("Please give consent to fetch your documents from DigiLocker.", "error")
        elif request.form.get("otp", "").strip() != DEMO_OTP:
            flash("That OTP isn't right. In this demo the OTP is " + DEMO_OTP + ".", "error")
        else:
            db = get_db()
            db.execute("UPDATE users SET kyc_verified=1 WHERE id=?", (g.user["id"],))
            db.commit()
            flash("You're verified. Welcome to the campus network!", "success")
            return redirect(url_for("discover"))
    return render_template("kyc.html", demo_otp=DEMO_OTP)


# --------------------------------------------------------------------------
# Routes: discover + listing
# --------------------------------------------------------------------------
@app.route("/discover")
@kyc_required
def discover():
    location = request.args.get("location", "")
    max_rate = request.args.get("max_rate", type=int)
    sort = request.args.get("sort", "price")
    ev_only = request.args.get("ev") == "1"

    sql = SCOOTER_SELECT + " WHERE s.status='available' AND s.owner_id != ?"
    args = [g.user["id"]]
    if location in LOCATIONS:
        sql += " AND s.location = ?"
        args.append(location)
    if max_rate:
        sql += " AND s.rate <= ?"
        args.append(max_rate)
    if ev_only:
        sql += " AND s.is_ev = 1"
    sql += {"rating": " ORDER BY avg_rating DESC, s.rate ASC",
            "newest": " ORDER BY s.id DESC"}.get(sort, " ORDER BY s.rate ASC")
    scooters = query(sql, args)

    counts = {r["location"]: r["c"] for r in query(
        "SELECT location, COUNT(*) c FROM scooters WHERE status='available' AND owner_id != ? GROUP BY location",
        (g.user["id"],))}
    return render_template("discover.html", scooters=scooters, counts=counts, selected=location,
                           max_rate=max_rate, sort=sort, ev_only=ev_only)


@app.route("/list", methods=["GET", "POST"])
@kyc_required
def list_scooter():
    form = {"model": "", "plate": "", "rate": "", "location": "", "notes": "", "is_ev": False}
    if request.method == "POST":
        form.update(model=request.form.get("model", "").strip(),
                    plate=request.form.get("plate", "").strip().upper(),
                    rate=request.form.get("rate", ""),
                    location=request.form.get("location", ""),
                    notes=request.form.get("notes", "").strip()[:200],
                    is_ev=bool(request.form.get("is_ev")))
        errors = []
        if len(form["model"]) < 2:
            errors.append("Enter the scooter model.")
        if len(form["plate"]) < 4:
            errors.append("Enter a valid registration number.")
        try:
            rate = int(form["rate"])
            if not MIN_RATE <= rate <= MAX_RATE:
                raise ValueError
        except ValueError:
            errors.append(f"Hourly rate must be between ₹{MIN_RATE} and ₹{MAX_RATE}.")
            rate = 0
        if form["location"] not in LOCATIONS:
            errors.append("Pick a parking spot on campus.")
        if not request.form.get("confirm"):
            errors.append("Please confirm that you own this scooter and hold a valid licence & RC.")
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            db = get_db()
            db.execute("INSERT INTO scooters (owner_id, model, plate, rate, location, notes, is_ev, created_at)"
                       " VALUES (?,?,?,?,?,?,?,?)",
                       (g.user["id"], form["model"], form["plate"], rate, form["location"],
                        form["notes"], int(form["is_ev"]), now()))
            db.commit()
            flash("Your scooter is live on the campus network.", "success")
            return redirect(url_for("my_scooters"))
    return render_template("list.html", form=form)


@app.route("/scooters/<int:scooter_id>")
@kyc_required
def scooter_detail(scooter_id):
    s = get_scooter(scooter_id)
    reviews = query("""SELECT r.stars, r.comment, r.created_at, u.name FROM ratings r
                       JOIN users u ON u.id = r.rater_id WHERE r.scooter_id=? ORDER BY r.id DESC LIMIT 5""",
                    (scooter_id,))
    return render_template("scooter.html", s=s, reviews=reviews, is_owner=s["owner_id"] == g.user["id"],
                           f=fare(s["rate"], 1))


# --------------------------------------------------------------------------
# Routes: booking, payment (mock), trips, ratings
# --------------------------------------------------------------------------
@app.route("/scooters/<int:scooter_id>/checkout", methods=["GET", "POST"])
@kyc_required
def checkout(scooter_id):
    s = get_scooter(scooter_id)
    if s["owner_id"] == g.user["id"]:
        flash("You can't book your own scooter.", "error")
        return redirect(url_for("scooter_detail", scooter_id=scooter_id))
    if s["status"] != "available":
        flash("Sorry, that scooter was just booked by someone else.", "error")
        return redirect(url_for("discover"))

    hours = request.values.get("hours", 1, type=int)
    hours = max(1, min(MAX_HOURS, hours or 1))
    f = fare(s["rate"], hours)

    if request.method == "POST":
        method = request.form.get("payment_method")
        if method not in PAYMENT_METHODS:
            flash("Choose a payment method.", "error")
            return render_template("checkout.html", s=s, f=f, methods=PAYMENT_METHODS)
        db = get_db()
        # atomic claim: only one rider can flip available -> booked
        claimed = db.execute("UPDATE scooters SET status='booked' WHERE id=? AND status='available'",
                             (scooter_id,)).rowcount
        if not claimed:
            db.rollback()
            flash("Sorry, that scooter was just booked by someone else.", "error")
            return redirect(url_for("discover"))
        # NOTE: swap this block for a Razorpay order/verify call in the live pilot
        cur = db.execute(
            "INSERT INTO bookings (scooter_id, rider_id, hours, rate, subtotal, insurance, commission,"
            " owner_earning, total, payment_method, txn_ref, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (scooter_id, g.user["id"], hours, f["rate"], f["subtotal"], f["insurance"], f["commission"],
             f["owner_earning"], f["total"], method, "PR" + secrets.token_hex(4).upper(), now()))
        db.commit()
        return redirect(url_for("booking_confirmed", booking_id=cur.lastrowid))
    return render_template("checkout.html", s=s, f=f, methods=PAYMENT_METHODS)


def get_booking(booking_id, rider_only=True):
    b = query("""SELECT b.*, s.model, s.plate, s.location, s.owner_id, u.name AS owner_name,
                        (SELECT stars FROM ratings r WHERE r.booking_id = b.id) AS my_stars
                 FROM bookings b JOIN scooters s ON s.id = b.scooter_id JOIN users u ON u.id = s.owner_id
                 WHERE b.id = ?""", (booking_id,), one=True)
    if b is None or (rider_only and b["rider_id"] != g.user["id"]):
        abort(404)
    return b


@app.route("/bookings/<int:booking_id>/confirmed")
@kyc_required
def booking_confirmed(booking_id):
    return render_template("confirmed.html", b=get_booking(booking_id))


@app.route("/trips")
@kyc_required
def trips():
    rows = query("""SELECT b.*, s.model, s.plate, s.location, u.name AS owner_name,
                           (SELECT stars FROM ratings r WHERE r.booking_id = b.id) AS my_stars
                    FROM bookings b JOIN scooters s ON s.id = b.scooter_id JOIN users u ON u.id = s.owner_id
                    WHERE b.rider_id = ? ORDER BY b.id DESC""", (g.user["id"],))
    return render_template("trips.html", trips=rows)


def _transition(booking_id, allowed_from, new_status, scooter_status=None, stamp=None):
    b = get_booking(booking_id)
    if b["status"] != allowed_from:
        flash("That action isn't available for this trip any more.", "error")
        return False
    db = get_db()
    extra = f", {stamp} = ?" if stamp else ""
    params = [new_status] + ([now()] if stamp else []) + [booking_id]
    db.execute(f"UPDATE bookings SET status = ?{extra} WHERE id = ?", params)
    if scooter_status:
        db.execute("UPDATE scooters SET status = ? WHERE id = ?", (scooter_status, b["scooter_id"]))
    db.commit()
    return True


@app.route("/trips/<int:booking_id>/start", methods=["POST"])
@kyc_required
def start_trip(booking_id):
    if _transition(booking_id, "confirmed", "active", stamp="started_at"):
        flash("Trip started. Ride safe, wear a helmet!", "success")
    return redirect(url_for("trips"))


@app.route("/trips/<int:booking_id>/end", methods=["POST"])
@kyc_required
def end_trip(booking_id):
    if _transition(booking_id, "active", "completed", scooter_status="available", stamp="ended_at"):
        flash("Trip completed. How was the ride?", "success")
    return redirect(url_for("trips"))


@app.route("/trips/<int:booking_id>/cancel", methods=["POST"])
@kyc_required
def cancel_trip(booking_id):
    if _transition(booking_id, "confirmed", "cancelled", scooter_status="available"):
        flash("Booking cancelled. (In production this triggers a refund.)", "info")
    return redirect(url_for("trips"))


@app.route("/trips/<int:booking_id>/rate", methods=["POST"])
@kyc_required
def rate_trip(booking_id):
    b = get_booking(booking_id)
    stars = request.form.get("stars", type=int)
    if b["status"] != "completed" or b["my_stars"] is not None:
        flash("This trip can't be rated.", "error")
    elif not stars or not 1 <= stars <= 5:
        flash("Pick a rating from 1 to 5 stars.", "error")
    else:
        db = get_db()
        db.execute("INSERT INTO ratings (booking_id, scooter_id, rater_id, stars, comment, created_at)"
                   " VALUES (?,?,?,?,?,?)",
                   (booking_id, b["scooter_id"], g.user["id"], stars,
                    request.form.get("comment", "").strip()[:200], now()))
        db.commit()
        flash("Thanks for your feedback!", "success")
    return redirect(url_for("trips"))


# --------------------------------------------------------------------------
# Routes: owner dashboard + platform metrics
# --------------------------------------------------------------------------
@app.route("/my-scooters")
@kyc_required
def my_scooters():
    rows = query(SCOOTER_SELECT + " WHERE s.owner_id = ? ORDER BY s.id DESC", (g.user["id"],))
    earned = query("""SELECT COALESCE(SUM(b.owner_earning), 0) e, COUNT(*) n FROM bookings b
                      JOIN scooters s ON s.id = b.scooter_id
                      WHERE s.owner_id = ? AND b.status = 'completed'""", (g.user["id"],), one=True)
    return render_template("my_scooters.html", scooters=rows, earned=earned["e"], trip_count=earned["n"])


@app.route("/my-scooters/<int:scooter_id>/toggle", methods=["POST"])
@kyc_required
def toggle_listing(scooter_id):
    s = get_scooter(scooter_id)
    if s["owner_id"] != g.user["id"]:
        abort(403)
    if s["status"] == "booked":
        flash("This scooter is on a trip right now.", "error")
    else:
        new = "paused" if s["status"] == "available" else "available"
        db = get_db()
        db.execute("UPDATE scooters SET status=? WHERE id=?", (new, scooter_id))
        db.commit()
        flash("Listing paused." if new == "paused" else "Listing is live again.", "info")
    return redirect(url_for("my_scooters"))


@app.route("/metrics")
@kyc_required
def metrics():
    m = {
        "listings": query("SELECT COUNT(*) c FROM scooters", one=True)["c"],
        "trips": query("SELECT COUNT(*) c FROM bookings WHERE status='completed'", one=True)["c"],
        "rating": query("SELECT ROUND(AVG(stars), 2) a FROM ratings", one=True)["a"] or 0,
        "students": query("SELECT COUNT(*) c FROM users WHERE kyc_verified=1", one=True)["c"],
        "gmv": query("SELECT COALESCE(SUM(subtotal),0) v FROM bookings WHERE status='completed'", one=True)["v"],
        "commission": query("SELECT COALESCE(SUM(commission),0) v FROM bookings WHERE status='completed'",
                            one=True)["v"],
        "insurance": query("SELECT COALESCE(SUM(insurance),0) v FROM bookings WHERE status='completed'",
                           one=True)["v"],
    }
    pct = {
        "listings": min(100, round(100 * m["listings"] / TARGETS["listings"])),
        "trips": min(100, round(100 * m["trips"] / TARGETS["trips"])),
        "rating": min(100, round(100 * m["rating"] / TARGETS["rating"])),
    }
    return render_template("metrics.html", m=m, pct=pct, targets=TARGETS)


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404, msg="We couldn't find that page."), 404


@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403, msg="You don't have access to that."), 403


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request.")), 400


# Initialise the DB whenever the module loads (works for `python app.py` and `flask run`)
init_db()

# if __name__ == "__main__":
#     port = int(os.environ.get("PORT", 5000))
#     app.run(host="127.0.0.1", port=port, debug=os.environ.get("PEERRIDE_DEBUG") == "1")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)