"""
Core smoke + logic tests.

Rewritten to match the current data model (price is an integer field, the
`Feature` model was removed long ago). Focused on the paths that handle money
and identity, since those are the ones that must never silently break.
"""
import json
import re
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.core.cache import cache

# Use an isolated in-memory cache for tests so rate-limit counters don't bleed
# between test methods and the real dev/prod file cache is never touched.
_TEST_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

from core.models import (
    SiteSettings, Category, Product, Order, OrderItem, PromoCode,
    VacancyPage, VacancyListing, FooterLink, Branch, DeliveryZone, UserProfile,
    ErrorLog, SmsSettings, Otp, DiscountCampaign,
)
from core.views import _normalize_phone, _clean_phone


@override_settings(CACHES=_TEST_CACHE)
class SiteSettingsSingletonTests(TestCase):
    def test_only_one_row_ever_exists(self):
        SiteSettings(company_name="First").save()
        SiteSettings(company_name="Second").save()
        self.assertEqual(SiteSettings.objects.count(), 1)
        self.assertEqual(SiteSettings.load().company_name, "Second")
        self.assertEqual(SiteSettings.load().pk, 1)


@override_settings(CACHES=_TEST_CACHE)
class ProductTests(TestCase):
    def test_price_properties(self):
        cat = Category.objects.create(name="Fruits", slug="fruits")
        p = Product.objects.create(name="Apple", category=cat, price=100, unit="kg",
                                   description="Sweet apples")
        self.assertEqual(p.price_main, "Rs. 100")
        self.assertEqual(p.price_unit, "kg")

    def test_slug_autogenerates_and_is_unique(self):
        cat = Category.objects.create(name="Fruits", slug="fruits")
        a = Product.objects.create(name="Green Apple", category=cat, price=50, description="x")
        b = Product.objects.create(name="Green Apple", category=cat, price=60, description="y")
        self.assertTrue(a.slug)
        self.assertNotEqual(a.slug, b.slug)


@override_settings(CACHES=_TEST_CACHE)
class OrderCodeTests(TestCase):
    def test_order_code_is_generated_and_unique(self):
        o1 = Order.objects.create(customer_name="A", customer_phone="9800000000",
                                  items_summary="x", total_price=100)
        o2 = Order.objects.create(customer_name="B", customer_phone="9800000001",
                                  items_summary="y", total_price=200)
        self.assertTrue(o1.order_code.startswith("FF-"))
        self.assertNotEqual(o1.order_code, o2.order_code)

    def test_status_change_stamps_updated_at(self):
        o = Order.objects.create(customer_name="A", customer_phone="9800000000",
                                 items_summary="x", total_price=100)
        self.assertIsNone(o.status_updated_at)
        o.status = "confirmed"
        o.save()
        self.assertIsNotNone(o.status_updated_at)


@override_settings(CACHES=_TEST_CACHE)
class PhoneNormalizationTests(TestCase):
    def test_normalize_strips_country_and_trunk_prefixes(self):
        self.assertEqual(_normalize_phone("+9779841234567"), "9841234567")
        self.assertEqual(_normalize_phone("9779841234567"), "9841234567")
        self.assertEqual(_normalize_phone("09841234567"), "9841234567")
        self.assertEqual(_normalize_phone("9841234567"), "9841234567")

    def test_clean_phone_removes_non_digits(self):
        self.assertEqual(_clean_phone("+977 984-123 4567"), "9779841234567")


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class ViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name="Fruits", slug="fruits")
        self.veg = Category.objects.create(name="Vegetables", slug="vegetables")
        self.apple  = Product.objects.create(name="Apple", category=self.cat, price=100, unit="kg", description="Apples", is_active=True)
        self.carrot = Product.objects.create(name="Carrot", category=self.veg, price=50, description="Carrots", is_active=True)
        self.hidden = Product.objects.create(name="Hidden", category=self.cat, price=10, description="Hidden", is_active=False)

    def test_home_only_shows_active_products(self):
        r = self.client.get(reverse("home"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Apple")
        self.assertNotContains(r, "Hidden")

    def test_products_api_filters_by_category(self):
        r = self.client.get(reverse("products-api"), {"category": "fruits"})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(len(data["products"]), 1)
        self.assertEqual(data["products"][0]["name"], "Apple")

    def test_health_check_reports_db(self):
        r = self.client.get("/health/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["database"], "connected")

    def test_guest_order_requires_all_fields(self):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({"items": [{"name": "Apple", "qty": 1}], "total": 100}),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 400)  # missing name/phone/address

    def test_guest_order_rejects_bad_phone(self):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"name": "Apple", "qty": 1}],
                "total": 100, "name": "Ram", "phone": "123", "address": "KTM",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 400)

    def test_guest_order_success_creates_record(self):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 2, "name": "Apple", "price_main": "Rs. 100", "price_unit": "kg"}],
                "total": 999,  # forged client total — server must ignore it
                "name": "Ram Sharma", "phone": "9841234567", "address": "Lazimpat, KTM",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["success"])
        self.assertEqual(Order.objects.count(), 1)
        # Server recomputed the total from the DB (2 × Rs.100 = 200), not the
        # forged 999 the client sent.
        order = Order.objects.first()
        self.assertEqual(int(order.total_price), 200)
        # Checkout now stores structured item rows + a real address field
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.items.first().name, "Apple")
        self.assertEqual(order.delivery_address, "Lazimpat, KTM")
        self.assertIn("• Apple (2 kg) — Rs. 100", order.items_summary)

    def test_order_ignores_forged_item_price(self):
        # An item with a bogus id can't be priced → order rejected, nothing stored.
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": 999999, "qty": 1, "name": "Ghost", "price_main": "Rs. 1"}],
                "total": 1, "name": "Ram", "phone": "9841234567", "address": "KTM",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class CacheBustingTests(TestCase):
    """
    Admin edits must appear on the next page load, not after the view cache
    TTL expires. Vacancy models were missing from the cache-bust signal list,
    so a new vacancy stayed invisible for up to 10 minutes.
    """
    def setUp(self):
        cache.clear()

    def test_new_vacancy_shows_immediately(self):
        page = VacancyPage.load()
        page.is_hiring = True
        page.save()
        self.client.get("/vacancy/")  # primes the view cache with zero listings
        VacancyListing.objects.create(title="Delivery Rider", description="Deliver fruit",
                                      how_to_apply="Call us")
        r = self.client.get("/vacancy/")
        self.assertContains(r, "Delivery Rider")

    def test_product_edit_busts_its_detail_page(self):
        cat = Category.objects.create(name="Fruits", slug="fruits")
        p = Product.objects.create(name="Apple", category=cat, price=100,
                                   unit="kg", description="Sweet")
        self.assertContains(self.client.get(f"/products/{p.slug}/"), "Rs. 100")
        p.price = 150
        p.save()
        self.assertContains(self.client.get(f"/products/{p.slug}/"), "Rs. 150")


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class StorefrontChromeTests(TestCase):
    """Zone-picker popup, footer custom links, branch phone visibility."""

    def setUp(self):
        cache.clear()
        self.zone = DeliveryZone.objects.create(name="Lazimpat", is_active=True)
        self.user = User.objects.create_user(username="9841234567", password="pass1234x")
        UserProfile.objects.create(user=self.user, phone="9841234567")

    def test_zone_picker_renders_for_logged_in_user(self):
        self.client.force_login(self.user)
        r = self.client.get("/")
        self.assertContains(r, "zone-overlay")
        self.assertContains(r, "Lazimpat")

    def test_zone_picker_absent_for_anonymous(self):
        r = self.client.get("/")
        self.assertNotContains(r, "zone-overlay")

    def test_set_zone_api_saves_zone(self):
        self.client.force_login(self.user)
        r = self.client.post("/api/set-zone/",
                             data=json.dumps({"zone_id": self.zone.pk}),
                             content_type="application/json")
        self.assertTrue(r.json()["success"])
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.delivery_zone_id, self.zone.pk)

    def test_footer_links_render_in_all_columns(self):
        FooterLink.objects.create(column="quick",    label="Quick Custom",   url="/q/")
        FooterLink.objects.create(column="products", label="Product Custom", url="/p/")
        FooterLink.objects.create(column="contact",  label="Contact Custom", url="/c/")
        r = self.client.get("/")
        self.assertContains(r, "Quick Custom")
        self.assertContains(r, "Product Custom")
        self.assertContains(r, "Contact Custom")

    def test_branch_phone_hidden_when_show_phone_off(self):
        Branch.objects.create(name="Thamel Shop", address="Thamel",
                              phone="014411111", show_phone=False, is_active=True)
        r = self.client.get("/contact/")
        self.assertContains(r, "Thamel Shop")
        self.assertNotContains(r, "014411111")

    def test_vacancy_text_keeps_the_shape_it_was_typed_in(self):
        # Rendered raw, a pasted job description collapsed into one run-on
        # block: every newline the admin typed was swallowed by HTML.
        page = VacancyPage.load()
        page.is_hiring = True
        page.save()
        VacancyListing.objects.create(
            title="Rider", location="Kathmandu", is_active=True,
            description="Intro line.\n\nDuties:\n- One\n- Two",
            how_to_apply="Call us.\nOr WhatsApp.",
        )
        html = self.client.get("/vacancy/").content.decode("utf-8", "ignore")
        self.assertIn("<br>", html)            # single newline -> line break
        self.assertIn("<p>Duties:", html)      # blank line -> new paragraph
        # <p> may not be nested inside <p>; browsers silently break the layout.
        # \b after the p so <path>/<polyline>/<picture> don't false-positive.
        self.assertNotRegex(html, r"<p\b[^>]*>[^<]*<p\b")

    def test_branch_without_phone_is_valid(self):
        Branch.objects.create(name="No Phone Shop", address="Patan", is_active=True)
        r = self.client.get("/contact/")
        self.assertContains(r, "No Phone Shop")


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class AdminSurfaceTests(TestCase):
    """
    Guards the admin against three regressions found in the surface audit:
    duplicated save buttons (save_on_top), and two pages that 500'd because
    format_html() was called with no arguments.
    """
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser(
            username="boss", email="boss@falfruit.test", password="pass1234x")
        self.client.force_login(self.admin)
        # /godpanel/ reads its own cookie (SeparateAdminSessionMiddleware)
        self.client.cookies["admin_sid"] = self.client.cookies["sessionid"].value

    def _get(self, url):
        r = self.client.get(url, follow=True)
        return r, r.content.decode("utf-8", "ignore")

    def test_settings_pages_have_exactly_one_save_button(self):
        # Singleton pages redirect from their changelist to the change form
        for slug in ("sitesettings", "aboutpage", "deliveryinfo",
                     "contactpage", "policypage", "vacancypage"):
            with self.subTest(page=slug):
                r, html = self._get(f"/godpanel/core/{slug}/")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(html.count('name="_save"'), 1)

    def test_site_settings_page_renders_warning_banner(self):
        # Regression: format_html() with no args raised TypeError -> HTTP 500
        r, html = self._get("/godpanel/core/sitesettings/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("WARNING", html)

    def test_no_raw_html_in_admin_descriptions_or_help_text(self):
        """
        Django renders admin fieldset descriptions and field help_text as RAW
        HTML. A literal tag in that text becomes a real element — the Delivery
        Information page said "paste a Google Maps <iframe> ..." which created
        an unclosed <iframe> that swallowed the rest of the document, so the
        Save button never rendered in the browser (it was present in the HTML
        source, which is why it looked fine server-side). Keep tags escaped.
        """
        from core.admin import falfruit_admin
        tag = re.compile(r"<\s*[a-zA-Z/!]")
        problems = []
        for model, model_admin in falfruit_admin._registry.items():
            for name, opts in (getattr(model_admin, "fieldsets", None) or ()):
                if tag.search(str(opts.get("description") or "")):
                    problems.append(f"{model.__name__} fieldset {name!r} description")
            for field in model._meta.get_fields():
                if tag.search(str(getattr(field, "help_text", "") or "")):
                    problems.append(f"{model.__name__}.{field.name} help_text")
        self.assertEqual(problems, [], f"Unescaped HTML in admin text: {problems}")

    def test_product_change_page_renders_with_zero_recipe_price(self):
        # Regression: the zero-price branch called format_html() with no args
        cat = Category.objects.create(name="Fruits", slug="fruits")
        p = Product.objects.create(name="Apple", category=cat, price=100,
                                   unit="kg", description="x", auto_price=True)
        r, _ = self._get(f"/godpanel/core/product/{p.pk}/change/")
        self.assertEqual(r.status_code, 200)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class SeoMetaTests(TestCase):
    """
    Every public page must carry a canonical URL and Open Graph tags.

    Regression: base.html bundles canonical/OG/Twitter inside {% block meta %},
    so any page overriding that block to set its own <title> silently dropped
    them — /about/, /info/, /contact/ and /vacancy/ had no link preview at all
    when shared on WhatsApp or Facebook.
    """
    def setUp(self):
        cache.clear()
        cat = Category.objects.create(name="Fruits", slug="fruits")
        Product.objects.create(name="Apple", category=cat, price=100,
                               unit="kg", description="Sweet apples", is_active=True)

    def test_public_pages_have_canonical_and_open_graph(self):
        for url in ("/", "/about/", "/info/", "/contact/", "/vacancy/",
                    "/products/apple/", "/category/fruits/"):
            with self.subTest(page=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                html = r.content.decode("utf-8", "ignore")
                self.assertRegex(html, r'<link rel="canonical" href="https?://[^"]+"')
                self.assertRegex(html, r'property="og:title"\s+content="[^"]+"')
                self.assertRegex(html, r'property="og:description"\s+content="[^"]+"')
                self.assertRegex(html, r'property="og:image"\s+content="https?://[^"]+"')

    def test_pages_have_exactly_one_h1(self):
        for url in ("/", "/about/", "/info/", "/contact/", "/vacancy/"):
            with self.subTest(page=url):
                html = self.client.get(url).content.decode("utf-8", "ignore")
                self.assertEqual(len(re.findall(r"<h1[\s>]", html)), 1)

    def test_titles_are_unique_across_pages(self):
        titles = {}
        for url in ("/", "/about/", "/info/", "/contact/", "/vacancy/"):
            html = self.client.get(url).content.decode("utf-8", "ignore")
            t = re.search(r"<title[^>]*>(.*?)</title>", html, re.S).group(1).strip()
            self.assertNotIn(t, titles, f"{url} duplicates the title of {titles.get(t)}")
            titles[t] = url

    def test_category_page_survives_missing_hero_image(self):
        # Regression: passing category.hero_image.url into the shared SEO
        # include raised ValueError when no image was uploaded -> HTTP 500.
        self.assertEqual(self.client.get("/category/fruits/").status_code, 200)

    def test_sitemap_and_robots_are_served(self):
        r = self.client.get("/sitemap.xml")
        self.assertEqual(r.status_code, 200)
        self.assertIn("/products/apple/", r.content.decode())
        r = self.client.get("/robots.txt")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Sitemap:", r.content.decode())


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class ErrorCaptureTests(TestCase):
    """
    Server-side and client-side errors both land in ErrorLog with the same
    fingerprint dedup. A recurring error must bump `count`, not create rows.
    """
    def setUp(self):
        cache.clear()

    def test_python_error_lands_in_errorlog(self):
        import logging
        from core.error_capture import DBErrorHandler
        handler = DBErrorHandler()
        try:
            raise ValueError("simulated 500 for tests")
        except ValueError:
            record = logging.LogRecord(
                "django.request", logging.ERROR, __file__, 0,
                "Internal Server Error: /boom/", None, exc_info=__import__("sys").exc_info(),
            )
            handler.emit(record)
        rows = ErrorLog.objects.all()
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().source, "server")
        self.assertIn("ValueError", rows.first().traceback)

    def test_same_error_dedups_bumps_count(self):
        from core.error_capture import record_client_error
        for _ in range(4):
            record_client_error(message="Same JS error", stack="a.js:1",
                                url="/", user_agent="ua", ip=None)
        self.assertEqual(ErrorLog.objects.count(), 1)
        self.assertEqual(ErrorLog.objects.first().count, 4)

    def test_different_errors_get_separate_rows(self):
        from core.error_capture import record_client_error
        record_client_error(message="A", stack="a.js:1", url="/", user_agent="", ip=None)
        record_client_error(message="B", stack="b.js:1", url="/", user_agent="", ip=None)
        self.assertEqual(ErrorLog.objects.count(), 2)

    def test_client_error_endpoint_rejects_wrong_origin(self):
        r = self.client.post("/api/error-report/",
                             data=json.dumps({"message": "x"}),
                             content_type="application/json",
                             HTTP_ORIGIN="https://evil.example")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(ErrorLog.objects.count(), 0)

    def test_client_error_endpoint_accepts_same_origin(self):
        r = self.client.post("/api/error-report/",
                             data=json.dumps({"message": "TypeError: undefined",
                                              "stack": "at foo (a.js:1)",
                                              "url": "https://testserver/"}),
                             content_type="application/json",
                             HTTP_ORIGIN="https://testserver")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ErrorLog.objects.filter(source="client").count(), 1)

    def test_broken_smtp_does_not_break_the_request(self):
        # A misconfigured SMTP password must never propagate up and 500 the
        # request that raised the original error we were trying to log.
        s = SiteSettings.load()
        s.enable_error_notifications = True
        s.error_notification_emails = "dev@example.test"
        s.smtp_email    = "sender@example.test"
        s.smtp_password = "garbage-password"
        s.save()
        from core.error_capture import record_client_error
        try:
            record_client_error(message="err", stack="", url="/", user_agent="", ip=None)
        except Exception as e:
            self.fail(f"log path raised: {e!r}")


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class ForgotPasswordOtpTests(TestCase):
    """
    The SMS/email OTP flow that replaced the old 'beg the admin to reset'
    PasswordResetRequest queue. SMS provider stays on 'log only' — no real
    API is dispatched, the OTP row is what we exercise.
    """
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="9841234567", password="old_pass1")
        self.user.email = "ram@example.com"; self.user.save()

    def test_step_one_creates_an_otp_for_a_known_phone(self):
        r = self.client.post("/forgot-password/",
                             {"channel": "sms", "destination": "9841234567"})
        self.assertRedirects(r, "/forgot-password/verify/")
        self.assertEqual(Otp.objects.filter(user=self.user).count(), 1)

    def test_step_one_pretends_success_for_unknown_number(self):
        # Never leak whether an account exists — same redirect, no row.
        r = self.client.post("/forgot-password/",
                             {"channel": "sms", "destination": "9999999999"})
        self.assertRedirects(r, "/forgot-password/verify/")
        self.assertEqual(Otp.objects.count(), 0)

    def test_verify_wrong_code_bumps_attempts_and_fails(self):
        self.client.post("/forgot-password/", {"channel": "sms", "destination": "9841234567"})
        r = self.client.post("/forgot-password/verify/",
                             {"code": "000000", "password": "newpass8", "password2": "newpass8"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Incorrect code")
        otp = Otp.objects.first()
        self.assertEqual(otp.attempts, 1)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("old_pass1"))

    def test_verify_correct_code_changes_password_and_marks_used(self):
        self.client.post("/forgot-password/", {"channel": "sms", "destination": "9841234567"})
        otp = Otp.objects.get()
        r = self.client.post("/forgot-password/verify/",
                             {"code": otp.code, "password": "newpass8", "password2": "newpass8"})
        self.assertRedirects(r, "/dashboard/")
        otp.refresh_from_db()
        self.assertTrue(otp.used)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("newpass8"))

    def test_expired_code_is_rejected(self):
        from django.utils import timezone
        from datetime import timedelta
        self.client.post("/forgot-password/", {"channel": "sms", "destination": "9841234567"})
        Otp.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        otp = Otp.objects.get()
        r = self.client.post("/forgot-password/verify/",
                             {"code": otp.code, "password": "newpass8", "password2": "newpass8"})
        self.assertContains(r, "expired")

    def test_sms_log_only_provider_never_hits_the_network(self):
        # A test failure here would mean the placeholder tried to send a real
        # HTTP request — which would happen inside urllib and be very slow.
        from core.sms import send_sms
        s = SmsSettings.load()
        s.enabled = True; s.provider = "log_only"; s.save()
        self.assertTrue(send_sms("9841234567", "Your code is 123456"))


@override_settings(CACHES=_TEST_CACHE)
class OrderItemTests(TestCase):
    """Structured order items: auto-fill, rebuild of summary text and total."""

    def setUp(self):
        cat = Category.objects.create(name="Fruits", slug="fruits")
        self.apple = Product.objects.create(name="Apple", category=cat, price=100,
                                            unit="kg", description="x")
        self.order = Order.objects.create(customer_name="Ram", customer_phone="9841234567",
                                          delivery_address="Lazimpat, KTM")

    def test_item_autofills_from_product(self):
        item = OrderItem.objects.create(order=self.order, product=self.apple, quantity=2)
        self.assertEqual(item.name, "Apple")
        self.assertEqual(item.unit, "kg")
        self.assertEqual(item.unit_price, 100)
        self.assertEqual(item.line_total, 200)

    def test_rebuild_regenerates_summary_and_total(self):
        OrderItem.objects.create(order=self.order, product=self.apple, quantity=2)
        OrderItem.objects.create(order=self.order, name="Delivery Charge",
                                 unit_price=50, quantity=1, is_addon=True)
        self.order.discount_amount = 30
        self.order.rebuild_from_items()
        self.order.refresh_from_db()
        self.assertEqual(int(self.order.total_price), 220)  # 200 + 50 − 30
        # Format must stay parseable by the Excel export
        self.assertIn("Location: Lazimpat, KTM", self.order.items_summary)
        self.assertIn("• Apple (2 kg) — Rs. 100", self.order.items_summary)
        self.assertIn("Add-ons:", self.order.items_summary)
        self.assertIn("• Delivery Charge — Rs. 50", self.order.items_summary)

    def test_rebuild_is_noop_for_legacy_text_orders(self):
        legacy = Order.objects.create(customer_name="B", customer_phone="9800000001",
                                      items_summary="old text", total_price=500)
        legacy.rebuild_from_items()
        legacy.refresh_from_db()
        self.assertEqual(legacy.items_summary, "old text")
        self.assertEqual(int(legacy.total_price), 500)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class CacheHeaderTests(TestCase):
    """
    PublicCacheHeadersMiddleware must never let personalised HTML (which embeds
    the user's name/email/phone) become publicly cacheable, and must never let
    a CDN cache /health/ (that would mask outages from uptime monitors).
    """
    def setUp(self):
        cache.clear()

    def test_anonymous_public_page_is_cdn_cacheable(self):
        r = self.client.get("/info/")
        self.assertIn("public", r["Cache-Control"])
        self.assertIn("Cookie", r.get("Vary", ""))

    def test_logged_in_page_is_never_publicly_cacheable(self):
        User.objects.create_user(username="9841234567", password="pass1234x")
        self.client.login(username="9841234567", password="pass1234x")
        r = self.client.get("/info/")
        self.assertIn("private", r["Cache-Control"])
        self.assertNotIn("public", r["Cache-Control"])

    def test_health_check_is_never_cached(self):
        r = self.client.get("/health/")
        self.assertIn("no-store", r["Cache-Control"])

    def test_products_api_keeps_its_own_cache_header(self):
        r = self.client.get(reverse("products-api"))
        self.assertEqual(r["Cache-Control"], "public, max-age=60")

    def test_rate_limit_ip_ignores_spoofed_forwarded_for_prefix(self):
        from core.views import _get_client_ip
        rf = self.client.get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 203.0.113.9").wsgi_request
        self.assertEqual(_get_client_ip(rf), "203.0.113.9")

    def test_cloudflare_connecting_ip_wins(self):
        # Behind Cloudflare Tunnel every request arrives from localhost, so
        # without CF-Connecting-IP all visitors share one rate-limit bucket.
        from core.views import _get_client_ip
        rf = self.client.get(
            "/",
            HTTP_CF_CONNECTING_IP="203.0.113.50",
            HTTP_X_FORWARDED_FOR="203.0.113.50, 172.71.0.1",
            REMOTE_ADDR="127.0.0.1",
        ).wsgi_request
        self.assertEqual(_get_client_ip(rf), "203.0.113.50")

    def test_falls_back_to_remote_addr_without_proxy_headers(self):
        from core.views import _get_client_ip
        rf = self.client.get("/", REMOTE_ADDR="198.51.100.7").wsgi_request
        self.assertEqual(_get_client_ip(rf), "198.51.100.7")


@override_settings(CACHES=_TEST_CACHE)
class PromoTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_percent_promo_discounts_correctly(self):
        PromoCode.objects.create(code="SAVE10", discount_type="percent", discount_value=10,
                                 is_active=True, min_order_amount=0)
        r = self.client.post(
            reverse("promo-validate-api"),
            data=json.dumps({"code": "SAVE10", "cart_total": 1000}),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["valid"])
        self.assertEqual(data["discount_amount"], 100)

    def test_min_order_amount_enforced(self):
        PromoCode.objects.create(code="BIG", discount_type="fixed", discount_value=50,
                                 is_active=True, min_order_amount=500)
        r = self.client.post(
            reverse("promo-validate-api"),
            data=json.dumps({"code": "BIG", "cart_total": 100}),
            content_type="application/json",
        )
        self.assertFalse(r.json()["valid"])

    def test_invalid_code_rejected(self):
        r = self.client.post(
            reverse("promo-validate-api"),
            data=json.dumps({"code": "NOPE", "cart_total": 1000}),
            content_type="application/json",
        )
        self.assertFalse(r.json()["valid"])


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
    PROTECTED_SUPERUSERS=["owner"],
)
class ProtectedOwnerAccountTests(TestCase):
    """
    The account(s) in settings.PROTECTED_SUPERUSERS are the site owner. No
    other admin — not even another superuser — may see, edit, demote, or
    delete them, and only an owner may hand out staff/superuser status.
    """
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_superuser(
            username="owner", email="owner@example.com", password="OwnerPass123!")
        self.other = User.objects.create_superuser(
            username="other", email="other@example.com", password="OtherPass123!")

    def _login_admin(self, username, password):
        self.client.login(username=username, password=password)
        # /godpanel/ reads its own cookie (SeparateAdminSessionMiddleware)
        self.client.cookies["admin_sid"] = self.client.cookies["sessionid"].value

    def test_owner_row_is_absent_from_another_admins_user_list(self):
        self._login_admin("other", "OtherPass123!")
        html = self.client.get("/godpanel/auth/user/").content.decode("utf-8", "ignore")
        self.assertIn("other", html)
        self.assertNotIn("owner@example.com", html)

    def test_another_admin_cannot_open_the_owner_by_guessing_the_url(self):
        self._login_admin("other", "OtherPass123!")
        r = self.client.get(f"/godpanel/auth/user/{self.owner.pk}/change/")
        self.assertIn(r.status_code, (302, 403, 404))

    def test_another_admin_cannot_demote_the_owner_by_posting(self):
        self._login_admin("other", "OtherPass123!")
        self.client.post(f"/godpanel/auth/user/{self.owner.pk}/change/",
                         {"username": "owner", "is_superuser": "", "is_staff": ""})
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_superuser)
        self.assertTrue(self.owner.is_staff)

    def test_permission_fields_are_read_only_for_non_owner_admins(self):
        from core.admin import falfruit_admin, ProtectedUserAdmin
        from django.test import RequestFactory
        ua  = falfruit_admin._registry[User]
        req = RequestFactory().get("/godpanel/auth/user/")
        req.user = self.other
        ro = ua.get_readonly_fields(req, self.other)
        for field in ProtectedUserAdmin.PERMISSION_FIELDS:
            self.assertIn(field, ro)

    def test_owner_still_manages_their_own_account_and_grants_permissions(self):
        from core.admin import falfruit_admin, ProtectedUserAdmin
        from django.test import RequestFactory
        ua  = falfruit_admin._registry[User]
        req = RequestFactory().get("/godpanel/auth/user/")
        req.user = self.owner
        self.assertTrue(ua.has_change_permission(req, self.owner))
        ro = ua.get_readonly_fields(req, self.other)
        for field in ProtectedUserAdmin.PERMISSION_FIELDS:
            self.assertNotIn(field, ro)

    def test_owner_is_undeletable_even_by_themselves(self):
        from core.admin import falfruit_admin
        from django.test import RequestFactory
        ua  = falfruit_admin._registry[User]
        req = RequestFactory().get("/godpanel/auth/user/")
        req.user = self.owner
        # Guards against a misclick locking everyone out of the site.
        self.assertFalse(ua.has_delete_permission(req, self.owner))


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class OrderInputQualityTests(TestCase):
    """
    Guest orders used to accept any non-empty name/address, which produced
    real junk in production: name "JUST 4 U", address "Fxgf". A rider cannot
    deliver to that, so it costs a phone call and a failed drop.
    """
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name="Fruits", slug="fruits")
        self.apple = Product.objects.create(name="Apple", category=self.cat,
                                            price=100, unit="kg",
                                            description="Apples", is_active=True)

    def _order(self, name, address, phone="9841234567"):
        return self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}],
                "total": 100, "name": name, "phone": phone, "address": address,
            }),
            content_type="application/json",
        )

    def test_rejects_the_exact_junk_seen_in_production(self):
        r = self._order("JUST 4 U", "Fxgf")
        self.assertEqual(r.status_code, 400)
        self.assertIn("number", r.json()["error"].lower())
        self.assertEqual(Order.objects.count(), 0)

    def test_rejects_name_containing_digits(self):
        r = self._order("Ram9", "Lazimpat, near Himalayan Bank, Kathmandu")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_rejects_too_short_address(self):
        r = self._order("Ram Sharma", "Fxgf")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_rejects_keyboard_mash_address(self):
        r = self._order("Ram Sharma", "asdfghjkl qwerty")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_accepts_a_normal_nepali_order(self):
        r = self._order("Ram Sharma", "Lazimpat, near Himalayan Bank, Kathmandu")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Order.objects.count(), 1)

    def test_accepts_a_devanagari_name(self):
        # Matras are Unicode category Mn, not isalpha(); a naive letters-only
        # check rejects every name written in Nepali.
        r = self._order("राम शर्मा", "Baneshwor Chowk, opposite Nabil Bank")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Order.objects.count(), 1)

    def test_accepts_a_single_word_name(self):
        # Single names are normal in Nepal.
        r = self._order("Sita", "Baneshwor Chowk, opposite Nabil Bank")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Order.objects.count(), 1)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class ClaimAccountAfterOrderTests(TestCase):
    """
    A guest who just ordered can become a user by setting a password only —
    no OTP, because friction at the moment of purchase costs conversions and
    every abandoned attempt would burn SMS credit.

    The guard rails that make that acceptable are what these tests pin down.
    """
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name="Fruits", slug="fruits")
        self.apple = Product.objects.create(name="Apple", category=self.cat,
                                            price=100, unit="kg",
                                            description="Apples", is_active=True)

    def _place_order(self, phone="9841234567"):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Ram Sharma", "phone": phone,
                "address": "Lazimpat, near Himalayan Bank, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        return r.json()

    def _claim(self, order_code, password="SecretPass1"):
        return self.client.post(
            reverse("claim-account-api"),
            data=json.dumps({"order_code": order_code, "password": password}),
            content_type="application/json",
        )

    def test_guest_can_claim_an_account_with_just_a_password(self):
        data = self._place_order()
        self.assertTrue(data["can_claim"])
        r = self._claim(data["order_code"])
        self.assertEqual(r.status_code, 200)
        user = User.objects.get(username="9841234567")
        self.assertEqual(user.first_name, "Ram Sharma")

    def test_the_order_is_attached_so_the_dashboard_is_not_empty(self):
        data = self._place_order()
        self._claim(data["order_code"])
        user = User.objects.get(username="9841234567")
        self.assertEqual(Order.objects.filter(user=user).count(), 1)

    def test_address_is_carried_into_the_profile(self):
        data = self._place_order()
        self._claim(data["order_code"])
        user = User.objects.get(username="9841234567")
        self.assertIn("Lazimpat", user.profile.address)

    def test_a_number_with_an_account_is_asked_to_sign_in_not_left_as_a_guest(self):
        # Superseded behaviour: the order used to go through as a guest order
        # and only the CLAIM was refused, leaving an orphan order the customer
        # would never see in their history. Now nothing is created at all and
        # the client is told to sign in.
        User.objects.create_user(username="9841234567", password="Existing1")
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Ram Sharma", "phone": "9841234567",
                "address": "Lazimpat, near Himalayan Bank, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["needs_login"])
        self.assertEqual(Order.objects.count(), 0)

    def test_cannot_claim_with_a_made_up_order_code(self):
        r = self._claim("FF-DOESNOTEXIST")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(User.objects.count(), 0)

    def test_cannot_claim_the_same_order_twice(self):
        data = self._place_order()
        self.assertEqual(self._claim(data["order_code"]).status_code, 200)
        self.client.logout()
        r = self._claim(data["order_code"])
        self.assertEqual(r.status_code, 400)

    def test_weak_password_is_rejected_and_creates_nothing(self):
        data = self._place_order()
        for weak in ("short1", "nodigitshere", "1234567"):
            r = self._claim(data["order_code"], password=weak)
            self.assertEqual(r.status_code, 400)
        self.assertEqual(User.objects.count(), 0)

    def test_cannot_claim_an_order_older_than_an_hour(self):
        from django.utils import timezone
        from datetime import timedelta
        data = self._place_order()
        Order.objects.update(created_at=timezone.now() - timedelta(hours=2))
        r = self._claim(data["order_code"])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(User.objects.count(), 0)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class DeliveryZoneInferenceTests(TestCase):
    """
    A logged-in order used to hard-fail with "set your delivery zone" even
    when the customer's saved address already named the zone. That forced a
    picker in the middle of checkout for information we already had.
    """
    def setUp(self):
        cache.clear()
        for n in ("Lazimpat", "Kathmandu", "Lalitpur", "Bhaktapur"):
            DeliveryZone.objects.get_or_create(name=n, defaults={"is_active": True})
        self.cat = Category.objects.create(name="Fruits", slug="fruits")
        self.apple = Product.objects.create(name="Apple", category=self.cat, price=100,
                                            unit="kg", description="x", is_active=True)
        self.user = User.objects.create_user(username="9841234567", password="Pass1234")

    def _order(self):
        self.client.login(username="9841234567", password="Pass1234")
        return self.client.post(
            reverse("order-api"),
            data=json.dumps({"items": [{"id": self.apple.id, "qty": 1}], "total": 100}),
            content_type="application/json",
        )

    def test_specific_zone_wins_over_the_general_one(self):
        from core.views import infer_delivery_zone
        # Addresses are written specific -> general, so the EARLIEST match is
        # the precise one. Longest-name matching would pick Kathmandu here.
        z = infer_delivery_zone("Lazimpat, near Himalayan Bank, Kathmandu")
        self.assertEqual(z.name, "Lazimpat")

    def test_order_succeeds_without_a_zone_when_the_address_names_one(self):
        UserProfile.objects.update_or_create(
            user=self.user,
            defaults={"phone": "9841234567", "delivery_zone": None,
                      "address": "Jawalakhel, Lalitpur"})
        r = self._order()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Order.objects.count(), 1)

    def test_the_inferred_zone_is_saved_so_it_is_only_worked_out_once(self):
        UserProfile.objects.update_or_create(
            user=self.user,
            defaults={"phone": "9841234567", "delivery_zone": None,
                      "address": "Jawalakhel, Lalitpur"})
        self._order()
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.delivery_zone.name, "Lalitpur")

    def test_unmatched_address_still_places_the_order(self):
        # No zone matched, but we know WHERE to deliver — that is enough.
        UserProfile.objects.update_or_create(
            user=self.user,
            defaults={"phone": "9841234567", "delivery_zone": None,
                      "address": "Somewhere unusual, Pokhara"})
        r = self._order()
        self.assertEqual(r.status_code, 200)

    def test_only_a_completely_empty_address_is_refused(self):
        UserProfile.objects.update_or_create(
            user=self.user,
            defaults={"phone": "9841234567", "delivery_zone": None, "address": ""})
        r = self._order()
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.json().get("needs_zone"))


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class PhoneAccountKeyTests(TestCase):
    """
    Register, login, checkout and account-claim must derive the SAME account
    key from the same person. They each had their own copy of the rule, so a
    customer who picked +91 registered as 919733445758 but checked out as
    9733445758 — same human, two keys, orders never linked to the account.
    """
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name="Fruits", slug="fruits")
        self.apple = Product.objects.create(name="Apple", category=self.cat, price=100,
                                            unit="kg", description="x", is_active=True)

    def test_nepal_numbers_keep_the_bare_ten_digits(self):
        from core.views import phone_to_username as k
        for typed in ("9841234567", "+9779841234567", "9779841234567", "09841234567"):
            self.assertEqual(k("+977", typed), "9841234567")

    def test_other_countries_are_prefixed_and_never_doubled(self):
        from core.views import phone_to_username as k
        for typed in ("9733445758", "919733445758", "+919733445758"):
            self.assertEqual(k("+91", typed), "919733445758")

    def test_checkout_detects_an_international_account(self):
        # The exact production case: registered with +91, then checks out.
        User.objects.create_user(username="919733445758", password="Pass1234")
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Ram Sharma", "phone": "9733445758", "country_code": "+91",
                "address": "Newroad, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["needs_login"])
        self.assertEqual(r.json()["phone"], "919733445758")
        self.assertEqual(Order.objects.count(), 0)

    def test_an_international_guest_can_order_and_claim(self):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Hari Thapa", "phone": "501234567", "country_code": "+971",
                "address": "Newroad, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["can_claim"])
        c = self.client.post(
            reverse("claim-account-api"),
            data=json.dumps({"order_code": r.json()["order_code"], "password": "SecretPass1"}),
            content_type="application/json",
        )
        self.assertEqual(c.status_code, 200)
        # Claimed under the SAME key their login will build.
        self.assertTrue(User.objects.filter(username="971501234567").exists())

    def test_nepal_still_rejects_a_wrong_length_number(self):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Ram Sharma", "phone": "98412", "country_code": "+977",
                "address": "Newroad, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 400)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class ShortNepalPhoneTests(TestCase):
    """
    Registration demanded exactly 10 digits for Nepal. Mobiles are 10, but
    landlines are shorter, so anyone with only a landline could not sign up.
    8-10 is now accepted, and the SAME key must come out of every form or the
    account and its orders drift apart again.
    """
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name="Fruits", slug="fruits")
        self.apple = Product.objects.create(name="Apple", category=self.cat, price=100,
                                            unit="kg", description="x", is_active=True)

    def test_an_eight_digit_number_can_register(self):
        r = self.client.post(reverse("register"), {
            "name": "Sita Karki", "phone": "44123456", "country_code": "+977",
            "address": "Newroad, Kathmandu",
            "password": "SecretPass1", "password2": "SecretPass1",
        })
        self.assertTrue(User.objects.filter(username="44123456").exists(), r.content[:200])

    def test_an_eight_digit_number_can_order(self):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Sita Karki", "phone": "44123456", "country_code": "+977",
                "address": "Newroad, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)

    def test_registering_then_ordering_yields_the_same_key(self):
        # The whole point: the account must be recognised at checkout.
        User.objects.create_user(username="44123456", password="SecretPass1")
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Sita Karki", "phone": "44123456", "country_code": "+977",
                "address": "Newroad, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.json()["needs_login"])

    def test_too_short_is_still_refused(self):
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 1}], "total": 100,
                "name": "Sita Karki", "phone": "4412", "country_code": "+977",
                "address": "Newroad, Kathmandu",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 400)


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    STATICFILES_STORAGE="django.contrib.staticfiles.storage.StaticFilesStorage",
    CACHES=_TEST_CACHE,
)
class DiscountCampaignTests(TestCase):
    """
    Sale pricing must be correct where it's SHOWN and — more importantly — where
    it's CHARGED. These lock the money path.
    """
    def setUp(self):
        cache.clear()
        self.cat = Category.objects.create(name="Fruits", slug="fruits")
        self.apple = Product.objects.create(name="Apple", category=self.cat, price=100,
                                            unit="kg", description="Apples", is_active=True)
        self.mango = Product.objects.create(name="Mango", category=self.cat, price=200,
                                            unit="kg", description="Mangoes", is_active=True)

    # ── engine ────────────────────────────────────────────────────────────────
    def test_category_campaign_applies_to_its_products(self):
        from core.discounts import apply_discounts
        c = DiscountCampaign.objects.create(name="Father's Day", percent=10, is_active=True)
        c.categories.add(self.cat)
        apply_discounts([self.apple])
        self.assertTrue(self.apple.on_sale)
        self.assertEqual(self.apple.sale_price, 90)          # 100 − 10%
        self.assertEqual(self.apple.original_price, 100)
        self.assertEqual(self.apple.sale_percent, 10)

    def test_highest_active_discount_wins(self):
        from core.discounts import discount_map
        cat10 = DiscountCampaign.objects.create(name="Cat 10", percent=10, is_active=True)
        cat10.categories.add(self.cat)
        prod25 = DiscountCampaign.objects.create(name="Prod 25", percent=25, is_active=True)
        prod25.products.add(self.apple)
        self.assertEqual(discount_map()[self.apple.id]["percent"], 25)

    def test_inactive_or_out_of_window_not_applied(self):
        from django.utils import timezone
        from datetime import timedelta
        from core.discounts import discount_map
        # switched off
        off = DiscountCampaign.objects.create(name="Off", percent=50, is_active=False)
        off.categories.add(self.cat)
        # active switch but window is in the future
        future = DiscountCampaign.objects.create(
            name="Future", percent=50, is_active=True,
            starts_at=timezone.now() + timedelta(days=1))
        future.categories.add(self.cat)
        # active switch but window already ended
        past = DiscountCampaign.objects.create(
            name="Past", percent=50, is_active=True,
            ends_at=timezone.now() - timedelta(days=1))
        past.categories.add(self.cat)
        self.assertNotIn(self.apple.id, discount_map())

    # ── display ───────────────────────────────────────────────────────────────
    def test_products_api_exposes_sale_fields(self):
        c = DiscountCampaign.objects.create(name="Sale", percent=20, is_active=True)
        c.products.add(self.mango)
        data = self.client.get(reverse("products-api"), {"category": "fruits"}).json()
        rows = {p["name"]: p for p in data["products"]}
        self.assertTrue(rows["Mango"]["on_sale"])
        self.assertEqual(rows["Mango"]["price"], 160)            # charged price = discounted
        self.assertEqual(rows["Mango"]["original_price"], 200)
        self.assertEqual(rows["Mango"]["discount_percent"], 20)
        self.assertFalse(rows["Apple"]["on_sale"])              # untouched product

    # ── the money path: what the customer is CHARGED ───────────────────────────
    def test_order_charges_the_discounted_price(self):
        c = DiscountCampaign.objects.create(name="Father's Day", percent=10, is_active=True)
        c.categories.add(self.cat)
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 2}],   # 2 × 100 → 2 × 90 = 180
                "total": 999,
                "name": "Ram Sharma", "phone": "9841234567", "address": "Lazimpat, KTM",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        order = Order.objects.get()
        self.assertEqual(int(order.total_price), 180)          # discounted, not 200
        self.assertEqual(int(order.items.first().unit_price), 90)

    def test_order_charges_full_price_without_a_sale(self):
        # Regression guard: no campaign → nothing changes, full price charged.
        r = self.client.post(
            reverse("order-api"),
            data=json.dumps({
                "items": [{"id": self.apple.id, "qty": 2}],
                "total": 999,
                "name": "Ram Sharma", "phone": "9841234567", "address": "Lazimpat, KTM",
            }),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(int(Order.objects.get().total_price), 200)
