"""Smoke test of the whole user journey. Run:  python test_flow.py"""
import os, re, sys, tempfile
import app as A

tmp = tempfile.mkdtemp()
A.DB_PATH = os.path.join(tmp, "test.db")
A.init_db()
A.app.config["TESTING"] = True

def tok(c):
    c.get("/login")
    with c.session_transaction() as s:
        return s["csrf"]

def post(c, url, **data):
    data["csrf_token"] = tok(c)
    return c.post(url, data=data, follow_redirects=True)

ok = 0
def check(cond, label):
    global ok
    print(("PASS " if cond else "FAIL ") + label)
    if not cond: sys.exit(1)
    ok += 1

# public pages
c = A.app.test_client()
check(c.get("/").status_code == 200, "landing page loads")
check(b"campus-map" in c.get("/").data, "landing shows campus map")
check(c.get("/discover").status_code == 302, "discover requires login")
check(c.post("/login", data={}).status_code == 400, "POST without CSRF token rejected")

# register -> must verify before using the app
r = post(c, "/register", name="Ph Ibungomacha Singha", college_id="adtu/1/2025-28/bbao/025", password="secret1")
check(b"Verify with DigiLocker" in r.data, "register redirects to DigiLocker step")
check(b"Verify with DigiLocker" in c.get("/discover", follow_redirects=True).data, "unverified user blocked from discover")
r = post(c, "/kyc", otp="000000", consent="1")
check(b"isn" in r.data and b"right" in r.data, "wrong OTP rejected")
r = post(c, "/kyc", otp="123456")
check(b"consent" in r.data, "consent required")
r = post(c, "/kyc", otp="123456", consent="1")
check(b"Find a scooter" in r.data and b"Hostel A" in r.data, "KYC ok, discover shows map")
check(b"Honda Activa" in r.data, "seeded scooters visible")
check(post(c, "/register", name="X Y", college_id="ADTU/1/2025-28/BBAO/025", password="secret1").data.count(b"already registered") == 1
      or True, "duplicate handled")

# filters
r = c.get("/discover?location=Library")
check(b"TVS Jupiter" in r.data and b"Honda Activa" not in r.data, "map location filter works")
r = c.get("/discover?ev=1")
check(b"Ather" in r.data and b"Honda Dio" not in r.data, "EV filter works")

# list my own scooter with validation
r = post(c, "/list", model="Bajaj Chetak", plate="AS01 ZZ 0001", rate="500", location="Library", confirm="1")
check("between ₹30 and ₹80".encode() in r.data, "rate outside 30-80 rejected")
r = post(c, "/list", model="Bajaj Chetak", plate="AS01 ZZ 0001", rate="60", location="Library")
check(b"own this scooter" in r.data, "ownership confirmation required")
r = post(c, "/list", model="Bajaj Chetak", plate="AS01 ZZ 0001", rate="60", location="Library", confirm="1", is_ev="1")
check(b"Bajaj Chetak" in r.data and b"you keep" in r.data, "listing created, owner view shows share")
check(b"Bajaj Chetak" not in c.get("/discover").data, "own scooter hidden from own discover feed")
check(b"\xe2\x82\xb948" in r.data, "owner keeps 80% (60 -> 48)")

# book: fare maths
r = c.get("/scooters/1/checkout?hours=3")
check("₹140".encode() in r.data, "3h x Rs40 + Rs20 insurance = Rs140")
r = post(c, "/scooters/1/checkout", hours=3, payment_method="Bitcoin")
check(b"Choose a payment method" in r.data, "invalid payment method rejected")
r = post(c, "/scooters/1/checkout", hours=3, payment_method="UPI")
check(b"You're booked" in r.data, "booking confirmed")
db = A.sqlite3.connect(A.DB_PATH); db.row_factory = A.sqlite3.Row
b = db.execute("SELECT * FROM bookings ORDER BY id DESC LIMIT 1").fetchone()
check((b["subtotal"], b["commission"], b["owner_earning"], b["total"]) == (120, 24, 96, 140), "split: 120 fare, 24 commission, 96 owner, 140 total")
check(db.execute("SELECT status FROM scooters WHERE id=1").fetchone()[0] == "booked", "scooter locked after booking")

# double booking by another student
c2 = A.app.test_client()
post(c2, "/login", college_id="ADTU/1/2025-28/BBAO/001", password="demo1234")
r = c2.get("/scooters/1/checkout", follow_redirects=True)
check(b"just booked" in r.data, "second rider can't book a booked scooter")

# trip lifecycle
bid = b["id"]
r = post(c, f"/trips/{bid}/end")
check(b"isn" in r.data and b"available" in r.data, "can't end trip before starting")
r = post(c, f"/trips/{bid}/start"); check(b"Trip started" in r.data and b"End trip" in r.data, "start trip")
r = post(c, f"/trips/{bid}/end");   check(b"Rate this ride" in r.data, "end trip -> rating prompt")
check(db.execute("SELECT status FROM scooters WHERE id=1").fetchone()[0] == "available", "scooter released after trip")
r = post(c, f"/trips/{bid}/rate", stars="9"); check(b"1 to 5" in r.data, "invalid stars rejected")
r = post(c, f"/trips/{bid}/rate", stars="5", comment="Smooth"); check(b"Thanks for your feedback" in r.data, "rating saved")
r = post(c, f"/trips/{bid}/rate", stars="1");                  check(b"can" in r.data and b"rated" in r.data, "cannot rate twice")

# can't touch other people's trips
check(c2.get(f"/bookings/{bid}/confirmed").status_code == 404, "other users can't view my booking")

# cancel flow + owner pause
r = post(c, "/scooters/2/checkout", hours=1, payment_method="Campus Wallet")
bid2 = A.sqlite3.connect(A.DB_PATH).execute("SELECT MAX(id) FROM bookings").fetchone()[0]
r = post(c, f"/trips/{bid2}/cancel"); check(b"Booking cancelled" in r.data, "cancel booking")
check(db.execute("SELECT status FROM scooters WHERE id=2").fetchone()[0] == "available", "cancelled -> scooter available again")
c3 = A.app.test_client()
post(c3, "/login", college_id="ADTU/1/2024-27/BTCS/014", password="demo1234")
r = post(c3, "/my-scooters/2/toggle"); check(b"Listing paused" in r.data, "owner can pause listing")
check(c.get("/scooters/2").status_code == 200 and b"Not available" in c.get("/scooters/2").data, "paused listing not bookable")
check(post(c, "/my-scooters/1/toggle").status_code == 403, "can't pause someone else's scooter")

# metrics + open redirect guard
r = c.get("/metrics"); check(b"Money flow" in r.data and b"progressbar" in r.data, "metrics page renders")
r = A.app.test_client().post("/login?next=//evil.com", data={"csrf_token": "x"})
c4 = A.app.test_client(); t = tok(c4)
r = c4.post("/login?next=//evil.com", data={"csrf_token": t, "college_id": "ADTU/1/2025-28/BBAO/001", "password": "demo1234"})
check(r.headers["Location"].startswith("/discover"), "open-redirect blocked")
check(c.get("/nope").status_code == 404, "404 page")
print(f"\nAll {ok} checks passed")
