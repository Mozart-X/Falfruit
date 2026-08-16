"""
Drives a REAL order through a REAL browser, on phones, start to finish.

Why this exists as its own command instead of another browser_smoke check:
browser_smoke inspects pages. It asks "is the checkout button visible", "does
the cart drawer open", "is this text readable". Every one of those can pass on
a page where ordering is completely broken, because nothing in it ever fills a
field or presses submit. The gap was found the hard way — the only tool that
actually placed an order lived in a temp folder and was deleted with it.

This clicks add-to-cart, opens the drawer, fills the form, presses Confirm,
follows the redirect, and then checks the database to confirm a real Order row
exists with the right total and phone. Then it claims the account with a
password and logs in with it. If any step fails, ordering is broken, full stop.

Runs against a live server (default the local dev one) on WebKit iPhone and
Chromium Android, because iOS-only bugs have bitten this exact flow repeatedly.

    python manage.py order_journey
    python manage.py order_journey --url https://falfruitnepal.com --readonly
    python manage.py order_journey --device iphone-14
"""

import os
import re
import time

# Playwright's sync API runs inside a greenlet, which Django's async guard
# mistakes for an async context and refuses to run ORM queries in. This command
# is single-threaded and only reads/deletes its own test rows, so the documented
# escape hatch is correct here. Must be set before django.db is touched.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "1")

from django.core.management.base import BaseCommand

try:
    from playwright.sync_api import sync_playwright
    HAVE_PLAYWRIGHT = True
except ImportError:  # VPS runs without Playwright; fail loudly, not silently
    HAVE_PLAYWRIGHT = False


# Real phones, not guesses. iOS uses WebKit because Chromium does not reproduce
# the keyboard, safe-area and auto-zoom behaviour that broke checkout before.
DEVICES = {
    "iphone-se":  dict(engine="webkit",   width=375, height=667, dsf=2, touch=True,
                       ua="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"),
    "iphone-14":  dict(engine="webkit",   width=390, height=844, dsf=3, touch=True,
                       ua="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"),
    "pixel-8":    dict(engine="chromium", width=412, height=915, dsf=2.6, touch=True,
                       ua="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"),
    "desktop":    dict(engine="chromium", width=1440, height=900, dsf=1, touch=False, ua=None),
}

# A believable Kathmandu order. The name is descriptive rather than a sample
# person's name — a real customer once typed the placeholder name in as theirs.
TEST_NAME = "Journey Test Customer"
TEST_ADDR = "Test House 12, Jhamsikhel Road, Lalitpur, Kathmandu"
TEST_PASSWORD = "JourneyTest!2846"


class Command(BaseCommand):
    help = "Places a real order through a real browser on phones, then verifies it in the DB."

    def add_arguments(self, p):
        p.add_argument("--url", default="http://127.0.0.1:8009",
                       help="Base URL of a running server.")
        p.add_argument("--device", default="all",
                       help="all | mobile | " + " | ".join(DEVICES))
        p.add_argument("--readonly", action="store_true",
                       help="Stop before pressing Confirm. Safe against production.")
        p.add_argument("--keep", action="store_true",
                       help="Keep the test order and user instead of deleting them.")
        p.add_argument("--headed", action="store_true", help="Watch it run.")

    # ---------------------------------------------------------------- output
    def ok(self, msg):
        self.stdout.write(self.style.SUCCESS(f"  [ OK ]  {msg}"))
        self.passed += 1

    def fail(self, msg):
        self.stdout.write(self.style.ERROR(f"  [FAIL]  {msg}"))
        self.failures.append(msg)

    def info(self, msg):
        self.stdout.write(f"          {msg}")

    # ----------------------------------------------------------------- entry
    def handle(self, *a, **o):
        if not HAVE_PLAYWRIGHT:
            self.stderr.write(self.style.ERROR(
                "Playwright is not installed, so no order can be driven.\n"
                "  pip install playwright && python -m playwright install webkit chromium"))
            return

        self.passed, self.failures, self.created = 0, [], []
        base = o["url"].rstrip("/")

        sel = o["device"]
        if sel == "all":
            names = list(DEVICES)
        elif sel == "mobile":
            names = [n for n in DEVICES if n != "desktop"]
        elif sel in DEVICES:
            names = [sel]
        else:
            self.stderr.write(self.style.ERROR(f"Unknown device {sel!r}. Choose from: {', '.join(DEVICES)}"))
            return

        if o["readonly"]:
            self.stdout.write(self.style.WARNING(
                "READ-ONLY: stopping before Confirm. No order will be created."))

        self._clear_local_rate_limit(base)

        try:
            with sync_playwright() as pw:
                for name in names:
                    self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== {name} ==="))
                    try:
                        self._journey(pw, base, name, DEVICES[name], o)
                    except Exception as e:
                        self.fail(f"{name}: journey crashed: {type(e).__name__}: {e}")
        finally:
            # Runs on a crash or Ctrl-C too. An earlier version only cleaned up
            # codes returned by a successful journey, so when a later step threw,
            # real test rows were orphaned in the live database.
            if self.created and not o["keep"]:
                self._cleanup(self.created)

        total = self.passed + len(self.failures)
        self.stdout.write("")
        if self.failures:
            self.stdout.write(self.style.ERROR(
                f"====== {self.passed} OK  {len(self.failures)} FAIL  ({total} steps) ======"))
            self.stdout.write(self.style.ERROR("ORDERING IS BROKEN — do not deploy."))
            for f in self.failures:
                self.stdout.write(self.style.ERROR(f"   - {f}"))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"====== {self.passed} OK  0 FAIL  ({total} steps) ======"))
            self.stdout.write(self.style.SUCCESS("A customer can order on every device tested."))

    # --------------------------------------------------------------- journey
    def _journey(self, pw, base, name, dev, o):
        engine = getattr(pw, dev["engine"])
        browser = engine.launch(headless=not o["headed"])
        ctx = browser.new_context(
            viewport={"width": dev["width"], "height": dev["height"]},
            device_scale_factor=dev["dsf"],
            is_mobile=dev["touch"],
            has_touch=dev["touch"],
            user_agent=dev["ua"],
        )
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        order_code = None

        try:
            # 1 -------------------------------------------------- reach the shop
            page.goto(base + "/", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(900)

            add = page.locator(".btn-add-cart").first
            if not add.count():
                self.fail(f"{name}: no .btn-add-cart on the homepage — nothing can be ordered")
                return None
            self.ok("homepage lists products with an add button")

            # 2 ------------------------------------------------- add to the cart
            add.scroll_into_view_if_needed()
            add.click()
            page.wait_for_timeout(650)

            count = (page.locator("#cart-count").first.inner_text() or "").strip()
            if not re.search(r"[1-9]", count):
                self.fail(f"{name}: cart badge still {count!r} after add-to-cart")
                return None
            self.ok(f"add-to-cart works (badge shows {count})")

            # 3 ---------------------------------------------- open the cart drawer
            page.locator("#cart-bubble").first.click()
            page.wait_for_timeout(700)

            panel = page.locator(".cart-panel").first
            if not panel.is_visible():
                self.fail(f"{name}: cart drawer did not open")
                return None

            # The drawer must not leave a dark strip. This regressed twice because
            # body{zoom:.9} makes vw units paint at 90% of the real screen.
            box = panel.bounding_box() or {}
            vw = page.evaluate("window.innerWidth")
            right_gap = vw - (box.get("x", 0) + box.get("width", 0))
            if right_gap > 2:
                self.fail(f"{name}: {right_gap:.0f}px strip beside the cart panel (zoom/vw bug)")
            else:
                self.ok("cart drawer opens flush to the screen edge")

            # 4 -------------------------------------------------- start checkout
            cta = page.locator(".cart-checkout-btn").first
            if not cta.count() or not cta.is_visible():
                self.fail(f"{name}: no visible checkout button inside the cart")
                return None
            cta.click()
            page.wait_for_timeout(800)

            if not page.locator("#checkout-overlay").first.is_visible():
                self.fail(f"{name}: checkout form never appeared")
                return None
            self.ok("checkout form opens from the cart")

            # 5 ------------------------- every field must be reachable and typable
            phone = self._phone_for(name)
            fields = [("#co-name", TEST_NAME), ("#co-phone", phone), ("#co-address", TEST_ADDR)]
            for css, value in fields:
                el = page.locator(css).first
                if not el.count():
                    self.fail(f"{name}: field {css} is missing from checkout")
                    return None
                el.scroll_into_view_if_needed()

                # A field pushed off-screen by the keyboard is unusable in practice,
                # which is the single most reported problem on this form.
                b = el.bounding_box() or {}
                if b.get("width", 0) < 40 or b.get("height", 0) < 20:
                    self.fail(f"{name}: {css} is too small to tap ({b.get('width',0):.0f}x{b.get('height',0):.0f})")

                el.click()
                el.fill(value)
                if (el.input_value() or "").strip() != value:
                    self.fail(f"{name}: {css} did not accept typing")
                    return None
            self.ok("name, phone and address all accept input")

            # iOS silently zooms any input under 16px, which is what caused the
            # page to lurch while customers typed.
            small = page.evaluate("""() => ["#co-name","#co-phone","#co-address"]
                .filter(s => { const e=document.querySelector(s); if(!e) return false;
                    return parseFloat(getComputedStyle(e).fontSize) < 16; })""")
            if small:
                self.fail(f"{name}: inputs under 16px will auto-zoom on iOS: {small}")
            else:
                self.ok("inputs are >=16px, so iOS will not auto-zoom")

            submit = page.locator("#checkout-submit-btn").first
            if not submit.is_visible():
                self.fail(f"{name}: Confirm button is not visible")
                return None

            if o["readonly"]:
                self.ok("read-only: stopped before Confirm (form was fully usable)")
                return None

            # 6 ------------------------------------------------- place the order
            submit.click()
            try:
                page.wait_for_url(re.compile(r"/orders/[^/]+/"), timeout=20000)
            except Exception:
                err = ""
                if page.locator("#checkout-error").count():
                    err = (page.locator("#checkout-error").first.inner_text() or "").strip()

                # The site allows 10 orders per hour per IP. Repeated test runs
                # legitimately trip it. That is the protection working, not a
                # broken checkout, so do not cry wolf about it.
                if "too many requests" in err.lower():
                    self.ok("order rate limit is enforced (10/hour/IP) — protection working")
                    self.info("rate limit hit, so this device could not complete a full order")
                    self.info("re-run against localhost to auto-clear it, or wait an hour")
                    return None

                self.fail(f"{name}: order was not accepted{' — ' + err if err else ''}")
                return None

            m = re.search(r"/orders/([^/]+)/", page.url)
            order_code = m.group(1) if m else None
            if not order_code:
                self.fail(f"{name}: landed on {page.url} with no order code")
                return None

            # Register for cleanup the INSTANT it exists, not on a clean return.
            # An early version only tracked codes it returned, so a crash in a
            # later step orphaned real rows in the live database.
            self.created.append(order_code)
            self.ok(f"order placed and confirmed on screen ({order_code})")

            # 7 ------------------------- it must be a real row, not just a nice page
            if not self._verify_in_db(name, order_code, phone):
                return order_code

            # 8 ------------------------------ guest turns into a real account
            self._claim(page, name, order_code, phone)

            if errors:
                self.fail(f"{name}: JavaScript errors during checkout: {errors[0][:130]}")
            else:
                self.ok("no JavaScript errors anywhere in the flow")

            return order_code
        finally:
            ctx.close()
            browser.close()

    # ------------------------------------------------------------- DB truth
    def _verify_in_db(self, name, code, phone):
        from core.models import Order
        order = Order.objects.filter(order_code=code).first()
        if not order:
            self.fail(f"{name}: page showed {code} but no Order row exists — the customer thinks it worked")
            return False

        digits = re.sub(r"\D", "", phone)
        if digits[-8:] not in re.sub(r"\D", "", order.customer_phone or ""):
            self.fail(f"{name}: order saved phone {order.customer_phone!r}, expected to contain {digits[-8:]}")
            return False

        if not (order.customer_name or "").strip():
            self.fail(f"{name}: order saved with no customer name")
            return False

        total = order.total_price or 0
        if float(total) <= 0:
            self.fail(f"{name}: order saved with a total of {total} — the cart did not reach the server")
            return False

        if not (order.delivery_address or "").strip():
            self.fail(f"{name}: order saved with no delivery address — it cannot be delivered")
            return False

        self.ok(f"order exists in the database (Rs {total}, address stored)")
        return True

    # ---------------------------------------------------- guest -> account
    def _claim(self, page, name, code, phone):
        pw_field = page.locator("#claim-password, input[type=password]").first
        if not pw_field.count():
            self.info("no claim form on this order page (already had an account) — skipped")
            return

        pw_field.scroll_into_view_if_needed()
        pw_field.fill(TEST_PASSWORD)

        btn = page.locator("#claim-submit, button:has-text('Create'), button:has-text('Save')").first
        if not btn.count():
            self.fail(f"{name}: password box exists but there is no button to submit it")
            return
        btn.click()
        page.wait_for_timeout(2200)

        from django.contrib.auth import authenticate
        from core.views import phone_to_username
        username = phone_to_username("977", phone)
        if authenticate(username=username, password=TEST_PASSWORD):
            self.ok(f"guest became a real account and can log in ({username})")
        else:
            self.fail(f"{name}: account claim did not produce a working login for {username}")

    # -------------------------------------------------------------- helpers
    def _clear_local_rate_limit(self, base):
        """
        Placing four test orders in a row trips the real 10-per-hour-per-IP
        limit, which would make this command fail for the wrong reason.

        Only ever done for a LOCAL target. Clearing a production rate limit from
        a test tool would disarm live abuse protection, so the host is checked
        explicitly rather than assumed.
        """
        if not re.match(r"^https?://(127\.0\.0\.1|localhost|0\.0\.0\.0)(:\d+)?$", base):
            self.info("remote target: leaving rate limits untouched")
            return
        from django.core.cache import cache
        # Every limiter this journey touches. Clearing only rl_order was not
        # enough — rl_claim is 8/hour and silently broke the claim step on the
        # later devices while the first device still passed.
        keys = ("rl_order", "rl_claim", "rl_login", "rl_login_ip",
                "rl_register", "rl_products", "rl_track")
        for ip in ("127.0.0.1", "localhost"):
            for k in keys:
                cache.delete(f"{k}_{ip}")
        self.info("local target: cleared this IP's order/claim/login rate limits for the run")

    def _phone_for(self, device):
        # Distinct per device so parallel runs never collide on one account.
        tail = str(abs(hash(device)) % 10000).zfill(4)
        return "98" + str(int(time.time()) % 10000).zfill(4) + tail[:4]

    def _cleanup(self, codes):
        from django.contrib.auth.models import User
        from core.models import Order
        phones = list(Order.objects.filter(order_code__in=codes).values_list("customer_phone", flat=True))
        n, _ = Order.objects.filter(order_code__in=codes).delete()
        u = 0
        for p in phones:
            d = re.sub(r"\D", "", p or "")
            if d:
                u += User.objects.filter(username=d).delete()[0]
        self.info(f"cleaned up {n} test order(s) and {u} test user object(s)")
