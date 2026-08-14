"""
Local smoke crawler — hits every page and form on a running Django dev
server as anonymous, logged-in customer, and staff admin, then writes an
HTML report of what worked / what broke.

Runs in a thread pool for speed, checks each response for the classes of
bug we've been hitting (5xx, missing save button on admin change pages,
runaway <iframe> in the DOM, stale-static 404s, dead nav links), and pulls
the last N rows from the ErrorLog table so tracebacks show up next to the
URL that produced them.

Usage:
    # in one terminal
    python manage.py runserver 8009

    # in another
    python manage.py crawl_smoke \\
        --url http://127.0.0.1:8009 \\
        --login-as 9841234567 --login-password devpass \\
        --admin-user admin --admin-password 'Falfruit@2024' \\
        --threads 6 --report smoke_report.html

    open smoke_report.html
"""
import html
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests
from django.core.management.base import BaseCommand, CommandError


# ── URL selection ────────────────────────────────────────────────────────────
SKIP_PATH_PREFIXES = ("/logout/", "/media/", "/static/", "/api/error-report/")
SKIP_URL_MATCH     = re.compile(
    r"^(mailto:|tel:|javascript:|https?://(?!127\.0\.0\.1|localhost)|/#)", re.I,
)

# Publicly-reachable seed URLs. Detail pages (product/category) are discovered
# via sitemap.xml so they scale with real content, not a hard-coded slug.
PUBLIC_SEEDS = [
    "/", "/about/", "/info/", "/contact/", "/vacancy/",
    "/login/", "/register/", "/forgot-password/",
    "/health/", "/robots.txt", "/sitemap.xml",
]

AUTHED_SEEDS = ["/dashboard/"]

# Every admin changelist we care about — the pages the client uses.
ADMIN_SEEDS = [
    "/godpanel/",
    "/godpanel/core/product/", "/godpanel/core/category/",
    "/godpanel/core/pricingextra/", "/godpanel/core/order/",
    "/godpanel/core/promocode/",
    "/godpanel/core/sitesettings/", "/godpanel/core/herophoto/",
    "/godpanel/core/herovideo/", "/godpanel/core/howstep/",
    "/godpanel/core/testimonial/", "/godpanel/core/aboutpage/",
    "/godpanel/core/deliveryinfo/", "/godpanel/core/contactpage/",
    "/godpanel/core/faqitem/", "/godpanel/core/policypage/",
    "/godpanel/core/branch/",
    "/godpanel/core/footerlink/", "/godpanel/core/feedbacksubmission/",
    "/godpanel/core/passwordresetrequest/",
    "/godpanel/core/smssettings/", "/godpanel/core/otp/",
    "/godpanel/core/vacancypage/", "/godpanel/core/vacancylisting/",
    "/godpanel/core/contactmessage/", "/godpanel/core/errorlog/",
    "/godpanel/core/userprofile/", "/godpanel/core/deliveryzone/",
    "/godpanel/auth/user/",
]


@dataclass
class Result:
    role:     str      # anon / user / admin
    method:   str      # GET / POST
    url:      str
    status:   int = 0
    ms:       int = 0
    size:     int = 0
    error:    str = ""
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return self.status and 200 <= self.status < 400 and not self.warnings and not self.error


# ── link discovery ───────────────────────────────────────────────────────────

class _LinkExtractor(HTMLParser):
    """Extract <a href>, <link href>, <script src>, <img src>, <form action>."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links     = []   # (kind, href/src/action)
        self.forms     = []   # (action, method, {name: type})
        self._in_form  = False
        self._form_ctx = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.links.append(("nav", a["href"]))
        elif tag == "link" and a.get("href") and (a.get("rel") or "").lower().startswith(("stylesheet","icon")):
            self.links.append(("asset", a["href"]))
        elif tag == "script" and a.get("src"):
            self.links.append(("asset", a["src"]))
        elif tag == "img" and a.get("src"):
            self.links.append(("asset", a["src"]))
        elif tag == "form":
            self._in_form  = True
            self._form_ctx = {"action": a.get("action") or "", "method": (a.get("method") or "GET").upper(), "fields": {}}
        elif self._in_form and tag == "input":
            n, t = a.get("name"), (a.get("type") or "text").lower()
            if n and t not in ("submit","button","image","reset"):
                self._form_ctx["fields"][n] = t
        elif self._in_form and tag in ("textarea","select") and a.get("name"):
            self._form_ctx["fields"][a["name"]] = tag

    def handle_endtag(self, tag):
        if tag == "form" and self._in_form:
            self.forms.append(self._form_ctx)
            self._in_form  = False
            self._form_ctx = None


def _absolute(base, href):
    return urljoin(base, href)


def _same_origin(a, b):
    ap, bp = urlparse(a), urlparse(b)
    return (ap.hostname, ap.port) == (bp.hostname, bp.port)


# ── sanity checks ────────────────────────────────────────────────────────────

_IFRAME_RE     = re.compile(r"<iframe\b", re.I)
_TITLE_RE      = re.compile(r"<title[^>]*>([^<]*)</title>", re.I | re.S)
_H1_RE         = re.compile(r"<h1\b", re.I)
_SAVE_BTN_RE   = re.compile(r'name="_save"')
_HREF_HASH_RE  = re.compile(r'href="#([^"]+)"')
_ID_RE         = re.compile(r'\bid="([^"]+)"')

# Warn if a page takes longer than this to render, since it's a smoke test on a
# local server without any real network — slow here means slow on the VPS too.
_SLOW_MS_THRESHOLD = 1500

# Paths that must never render successfully to an anonymous visitor: they
# should either 302 to /login/ or 404. If any of these return 200 anon, the
# view is silently leaking a private page.
_AUTH_REQUIRED_PATHS = (
    "/dashboard/",           # customer account
    "/godpanel/core/",       # admin proper
    "/godpanel/auth/",       # admin user management
)


def _sanity(url, body, is_html, status, ms, role, headers):
    """Cheap DOM heuristics that catch the class of bug we've been fixing."""
    warns = []

    # ── size/speed check runs on every response (HTML or not) ────────────────
    if status and 200 <= status < 400 and ms > _SLOW_MS_THRESHOLD:
        warns.append(f"slow response: {ms}ms")

    # ── private-page cache-control: never let a CDN cache authenticated HTML.
    # This is the exact bug we fixed for /contact/ leaking hidden-input email.
    if role != "anon" and "html" in (headers.get("Content-Type") or "").lower():
        cc = (headers.get("Cache-Control") or "").lower()
        if cc and "public" in cc and "no-store" not in cc:
            warns.append("private page has public Cache-Control (CDN could leak it)")

    # ── auth-leak: private URL must NOT render 200 to anonymous ──────────────
    if role == "anon" and status and 200 <= status < 300:
        for prefix in _AUTH_REQUIRED_PATHS:
            # login pages under those prefixes are the one exception
            if url.split("?")[0].endswith(prefix) or ("/godpanel/login/" in url):
                continue
            path = urlparse(url).path
            if path.startswith(prefix):
                warns.append("auth-required page returned 200 to anonymous")
                break

    if not is_html:
        return warns

    # ── too many iframes = help-text HTML escape or content-injection ───────
    if len(_IFRAME_RE.findall(body)) > 2:
        warns.append("many <iframe> tags in response — help-text escape?")

    # ── every real page needs a <title> ──────────────────────────────────────
    if url.startswith("/") and "<html" in body.lower() and not _TITLE_RE.search(body):
        warns.append("no <title> tag")

    # ── exactly one <h1>, except admin (whose login has none) ────────────────
    if "<html" in body.lower():
        n = len(_H1_RE.findall(body))
        if n > 1 and "godpanel" not in url:
            warns.append(f"{n} <h1> tags (should be 1)")

    # ── admin object-edit pages need the Save button ─────────────────────────
    if re.search(r"/godpanel/[^/]+/[^/]+/[^/]+/change/?$", url) and not _SAVE_BTN_RE.search(body):
        warns.append("admin change page has no Save button")

    # ── broken internal fragment links: href="#foo" but no id="foo" here ────
    hashes = set(_HREF_HASH_RE.findall(body)) - {"", "top", "content-start"}
    if hashes:
        ids = set(_ID_RE.findall(body))
        # Templates use hash links to jump to the products grid on the home page
        # etc.; those IDs are in the HTML the browser assembled from the current
        # response, so we only flag anchors that also aren't in this page.
        broken = hashes - ids
        if broken:
            warns.append(f"internal anchor(s) with no matching id: {', '.join(sorted(broken)[:5])}")

    return warns


def _extract_assets(body, base_url):
    """Return every same-origin CSS/JS/image href referenced in a document."""
    ex = _LinkExtractor()
    try:
        ex.feed(body)
    except Exception:
        return []
    out = []
    for kind, href in ex.links:
        if kind != "asset" or not href or SKIP_URL_MATCH.search(href):
            continue
        u = _absolute(base_url, href)
        # Skip data:/blob:/# etc — same_origin doesn't like those
        if not u.startswith(("http://", "https://")):
            continue
        if _same_origin(u, base_url):
            out.append(u)
    # Dedup preserving order
    return list(dict.fromkeys(out))


# ── the command ──────────────────────────────────────────────────────────────

class Command(BaseCommand):
    help = "Crawl the local site as anon + user + admin, POST every form, and write an HTML report."

    def add_arguments(self, parser):
        parser.add_argument("--url",     default="http://127.0.0.1:8009",
                            help="Base URL of a runserver instance (default: %(default)s).")
        parser.add_argument("--threads", type=int, default=6)
        parser.add_argument("--report",  default="smoke_report.html")
        parser.add_argument("--login-as",        help="Customer username (a phone number).")
        parser.add_argument("--login-password")
        parser.add_argument("--admin-user")
        parser.add_argument("--admin-password")
        parser.add_argument("--fuzz-forms", action="store_true",
                            help="Also POST every discovered form with junk (may create DB rows).")
        parser.add_argument("--max-links",  type=int, default=180,
                            help="Ceiling on additional URLs discovered per role (safety cap).")

    def handle(self, *args, **opts):
        base = opts["url"].rstrip("/")

        # ── Sanity: is the server actually up? ────────────────────────────────
        try:
            r = requests.get(base + "/health/", timeout=5)
            self.stdout.write(f"health: {r.status_code} -> {r.text[:80] if r.text else '(empty)'}")
        except requests.RequestException as e:
            raise CommandError(f"can't reach {base}: {e}\nStart the dev server first (manage.py runserver 8009).")

        # ── Log in the two authenticated sessions ─────────────────────────────
        anon    = requests.Session();  anon.role_label = "anon"
        user    = self._login(base, "/login/",           opts.get("login_as"),   opts.get("login_password"))    if opts.get("login_as")   else None
        admin_s = self._admin_login(base, "/godpanel/login/", opts.get("admin_user"),  opts.get("admin_password")) if opts.get("admin_user") else None
        if user:    user.role_label    = "user"
        if admin_s: admin_s.role_label = "admin"

        # ── Discover the URL universe per role ────────────────────────────────
        seeds = []
        seeds += [("anon",  "GET", base + p) for p in PUBLIC_SEEDS]
        if user:
            seeds += [("user",  "GET", base + p) for p in PUBLIC_SEEDS + AUTHED_SEEDS]
        if admin_s:
            seeds += [("admin", "GET", base + p) for p in ADMIN_SEEDS]

        # Also parse sitemap for detail pages once
        seeds += self._sitemap_urls(base, anon)

        started = time.time()
        results = []
        seen = set()

        # ── Phase 1: seeds — parallel GET ─────────────────────────────────────
        results += self._crawl(seeds, anon, user, admin_s, opts["threads"])
        for r in results:
            seen.add((r.role, r.url))

        # ── Phase 2: BFS one level into any pages that returned HTML ──────────
        follow = []
        cap    = opts["max_links"]
        for res in list(results):
            if not (200 <= res.status < 300) or "html" not in (res.error and "" or ""):
                pass
            body = getattr(res, "_body", "")
            if not body:
                continue
            ex = _LinkExtractor()
            try:
                ex.feed(body)
            except Exception:
                continue
            for kind, href in ex.links:
                if SKIP_URL_MATCH.search(href) or not href:
                    continue
                url = _absolute(res.url, href)
                if not _same_origin(url, base + "/"):
                    continue
                path = urlparse(url).path
                if any(path.startswith(p) for p in SKIP_PATH_PREFIXES):
                    continue
                key = (res.role, url)
                if key in seen:
                    continue
                seen.add(key)
                follow.append((res.role, "GET", url))
                if len(follow) >= cap:
                    break
            if len(follow) >= cap:
                break

        if follow:
            results += self._crawl(follow, anon, user, admin_s, opts["threads"])

        # ── Phase 2b: verify every CSS/JS/image referenced from any HTML page.
        # Catches: bumped a version query string but forgot collectstatic, hero
        # image path typo, an SVG icon 404 (browser network tab noise). One
        # HEAD request per unique asset URL, shared across roles.
        asset_urls = set()
        for r in results:
            body = getattr(r, "_body", "")
            if body:
                for u in _extract_assets(body, base + "/"):
                    asset_urls.add(u)
        asset_results = self._crawl_assets(sorted(asset_urls), anon, opts["threads"])
        results += asset_results

        # ── Phase 3: form fuzz (opt-in) ───────────────────────────────────────
        if opts["fuzz_forms"]:
            form_probes = self._collect_form_probes(results, base)
            results += self._crawl(form_probes, anon, user, admin_s, opts["threads"])

        elapsed = time.time() - started

        # ── Pull the ErrorLog rows written during this run ───────────────────
        errors = self._recent_errorlog(since_epoch=started)

        # ── Write the report ──────────────────────────────────────────────────
        path = opts["report"]
        _write_report(path, results, errors, base=base, seconds=elapsed)
        summary = self._summary(results)
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(f"Wrote {path}"))
        self.stdout.write(summary)

    # ── helpers ──────────────────────────────────────────────────────────────

    def _login(self, base, path, username, password):
        s = requests.Session()
        r = s.get(base + path)
        csrf = re.search(r'name="csrfmiddlewaretoken"\s+value="([^"]+)"', r.text)
        if not csrf:
            self.stdout.write(self.style.WARNING(f"[{path}] no CSRF token — is the login page shape unchanged?"))
            return None
        r = s.post(base + path, data={
            "csrfmiddlewaretoken": csrf.group(1),
            "identifier":  username,
            "country_code":"+977",
            "password":    password,
        }, headers={"Referer": base + path}, allow_redirects=True)
        if "/dashboard/" not in r.url:
            self.stdout.write(self.style.WARNING(f"customer login didn't reach /dashboard/ — got {r.url}"))
            return None
        return s

    def _admin_login(self, base, path, username, password):
        s = requests.Session()
        r = s.get(base + path)
        csrf = re.search(r'name="csrfmiddlewaretoken"\s+value="([^"]+)"', r.text)
        if not csrf:
            self.stdout.write(self.style.WARNING(f"[{path}] no CSRF token — admin login shape unchanged?"))
            return None
        r = s.post(base + path, data={
            "csrfmiddlewaretoken": csrf.group(1),
            "username": username, "password": password, "next": "/godpanel/",
        }, headers={"Referer": base + path}, allow_redirects=True)
        # Copy the sessionid to admin_sid — the site uses SeparateAdminSessionMiddleware
        sid = s.cookies.get("sessionid")
        if sid:
            s.cookies.set("admin_sid", sid, path="/")
        if r.status_code != 200 or "/godpanel/login" in r.url:
            self.stdout.write(self.style.WARNING(f"admin login failed — got {r.url} / {r.status_code}"))
            return None
        return s

    def _sitemap_urls(self, base, sess):
        try:
            r = sess.get(base + "/sitemap.xml", timeout=5)
        except requests.RequestException:
            return []
        if r.status_code != 200:
            return []
        locs = re.findall(r"<loc>([^<]+)</loc>", r.text)
        out = []
        for u in locs:
            u = u.strip()
            if _same_origin(u, base + "/"):
                out.append(("anon", "GET", u))
        return out[:80]  # sensible cap

    def _crawl(self, jobs, anon, user, admin_s, threads):
        sessions = {"anon": anon, "user": user, "admin": admin_s}
        out = []
        with ThreadPoolExecutor(max_workers=threads) as ex:
            futures = [ex.submit(_fetch, sessions.get(role), method, url) for role, method, url in jobs]
            for f in as_completed(futures):
                res = f.result()
                if res is not None:
                    out.append(res)
        return out

    def _crawl_assets(self, urls, sess, threads):
        """HEAD every referenced same-origin asset once. Broken means 404 or 5xx."""
        out = []
        def _head(url):
            res = Result(role="asset", method="HEAD", url=url)
            t0 = time.time()
            try:
                r = sess.head(url, allow_redirects=True, timeout=8)
            except requests.RequestException as e:
                res.error = f"{type(e).__name__}: {e}"
                res.ms = int((time.time() - t0) * 1000)
                return res
            res.status = r.status_code
            res.ms     = int((time.time() - t0) * 1000)
            res.size   = int(r.headers.get("Content-Length") or 0)
            if r.status_code == 404:
                res.error = "asset 404 — page references a static/media path that isn't served"
            elif r.status_code >= 500:
                res.error = f"asset HTTP {r.status_code}"
            return res
        with ThreadPoolExecutor(max_workers=threads) as ex:
            futures = [ex.submit(_head, u) for u in urls]
            for f in as_completed(futures):
                out.append(f.result())
        return out

    def _collect_form_probes(self, results, base):
        probes = []
        for r in results:
            if r.method != "GET" or not (200 <= r.status < 400):
                continue
            body = getattr(r, "_body", "")
            if not body or "<form" not in body.lower():
                continue
            ex = _LinkExtractor()
            try: ex.feed(body)
            except Exception: continue
            for form in ex.forms:
                if form["method"] != "POST":
                    continue
                target = _absolute(r.url, form["action"] or r.url)
                if any(urlparse(target).path.startswith(p) for p in ("/logout/", "/api/error-report/")):
                    continue
                data = {}
                for name, ftype in form["fields"].items():
                    if name == "csrfmiddlewaretoken":
                        continue
                    if ftype in ("email",):
                        data[name] = "smoke@example.test"
                    elif ftype in ("tel", "number"):
                        data[name] = "9812345678"
                    elif ftype == "password":
                        data[name] = "smokepass1"
                    else:
                        data[name] = "smoke"
                probes.append((r.role, "POST", target + "?_smokedata=" + _pack(data)))
        return probes

    def _recent_errorlog(self, since_epoch):
        from django.utils import timezone
        from datetime import datetime as dt
        from core.models import ErrorLog
        cutoff = timezone.make_aware(dt.fromtimestamp(since_epoch))
        return list(ErrorLog.objects.filter(last_seen__gte=cutoff).order_by("-last_seen")[:50])

    def _summary(self, results):
        buckets = {"passed": 0, "warned": 0, "failed": 0}
        for r in results:
            if r.error or (r.status and r.status >= 500):
                buckets["failed"] += 1
            elif r.warnings:
                buckets["warned"] += 1
            else:
                buckets["passed"] += 1
        return (
            self.style.SUCCESS(f"passed {buckets['passed']}") + "  " +
            self.style.WARNING(f"warned {buckets['warned']}") + "  " +
            self.style.ERROR(f"failed {buckets['failed']}") + f"  ({len(results)} total)"
        )


# ── worker / packing helpers (module-scoped so ThreadPoolExecutor can pickle) ──

def _pack(data):
    from base64 import urlsafe_b64encode
    from json import dumps
    return urlsafe_b64encode(dumps(data).encode()).decode()


def _unpack(url):
    from base64 import urlsafe_b64decode
    from json import loads
    from urllib.parse import urlparse, parse_qs, urlunparse
    p = urlparse(url)
    q = parse_qs(p.query)
    if "_smokedata" not in q:
        return url, None
    data = loads(urlsafe_b64decode(q["_smokedata"][0]))
    return urlunparse(p._replace(query="")), data


def _fetch(sess, method, url):
    if sess is None:
        return None
    real_url, form_data = _unpack(url) if method == "POST" else (url, None)
    res = Result(role=getattr(sess, "role_label", "?"), method=method, url=real_url)
    t0 = time.time()
    try:
        if method == "POST":
            # Grab a CSRF token first — Django rejects same-origin POST without one.
            csrf = sess.cookies.get("csrftoken")
            if not csrf:
                probe = sess.get(real_url, timeout=8)
                csrf  = sess.cookies.get("csrftoken") or ""
            data = dict(form_data or {})
            data.setdefault("csrfmiddlewaretoken", csrf or "")
            r = sess.post(real_url, data=data,
                          headers={"Referer": real_url, "X-CSRFToken": csrf or ""},
                          timeout=15, allow_redirects=True)
        else:
            r = sess.get(real_url, timeout=15, allow_redirects=True)
    except requests.RequestException as e:
        res.error = f"{type(e).__name__}: {e}"
        res.ms    = int((time.time() - t0) * 1000)
        return res

    res.status  = r.status_code
    res.ms      = int((time.time() - t0) * 1000)
    res.size    = len(r.content)
    body        = r.text if "text/html" in (r.headers.get("Content-Type") or "") else ""
    res._body   = body
    res.warnings = _sanity(real_url, body, bool(body), r.status_code, res.ms, res.role, r.headers)
    if r.status_code >= 500:
        res.error = f"HTTP {r.status_code}"
    elif r.status_code == 404 and method == "GET":
        res.warnings.append("HTTP 404")
    return res


# Tag session objects with their role so _fetch can label results — plain
# attribute assignment on Session works and doesn't confuse requests internals.
_orig_session_init = requests.Session.__init__
def _tagged_init(self, *a, **kw):
    _orig_session_init(self, *a, **kw)
    self.role_label = getattr(self, "role_label", "anon")
requests.Session.__init__ = _tagged_init


# ── HTML report ──────────────────────────────────────────────────────────────

_CSS = """
:root {
  --bg:#0d1117; --card:#161b22; --line:#30363d; --text:#c9d1d9; --muted:#8b949e;
  --green:#3fb950; --red:#f85149; --amber:#d29922; --blue:#58a6ff; --pink:#ee2178;
}
* { box-sizing: border-box; }
body { margin:0; padding:0 0 4rem; background:var(--bg); color:var(--text);
       font-family: -apple-system, "Segoe UI", Inter, Roboto, sans-serif; font-size:14px; line-height:1.55; }
header { padding: 2.2rem 2rem 1.5rem; border-bottom: 1px solid var(--line);
         background: linear-gradient(180deg, #10161c 0%, transparent 100%); }
h1 { margin: 0 0 .3rem; font-size: 1.65rem; letter-spacing: -.01em; }
.sub { color: var(--muted); font-size: .88rem; }
.grid { display:grid; gap:1rem; padding:1.5rem 2rem;
        grid-template-columns: repeat(auto-fit, minmax(160px,1fr)); }
.stat { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:1rem 1.1rem; }
.stat .n { font-size: 1.9rem; font-weight: 700; letter-spacing: -.02em; }
.stat .l { color:var(--muted); font-size:.78rem; text-transform:uppercase; letter-spacing:.05em; margin-top:.15rem; }
.n.ok { color:var(--green); } .n.warn { color:var(--amber); } .n.err { color:var(--red); }
main { padding: 0 2rem; }
section { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:1.2rem 1.3rem; margin-top:1.4rem; }
section h2 { margin:0 0 .9rem; font-size:1.05rem; letter-spacing:.02em; }
table { width:100%; border-collapse: collapse; font-size:.86rem; }
th, td { text-align:left; padding: .55rem .7rem; border-bottom: 1px solid var(--line); vertical-align: top; }
th { color:var(--muted); font-weight:600; text-transform:uppercase; letter-spacing:.06em; font-size:.72rem; }
td.url { font-family: ui-monospace, Menlo, Consolas, monospace; word-break: break-all; max-width: 40vw; }
.pill { display:inline-block; padding: .12rem .5rem; border-radius: 999px;
        font-size:.72rem; font-weight:600; letter-spacing:.02em; }
.pill.ok    { background: rgba(63,185,80,.14); color: var(--green); }
.pill.err   { background: rgba(248,81,73,.16); color: var(--red); }
.pill.warn  { background: rgba(210,153,34,.16); color: var(--amber); }
.pill.info  { background: rgba(88,166,255,.14); color: var(--blue); }
.role { text-transform: uppercase; letter-spacing:.06em; font-size:.68rem; opacity:.7; }
.bar { display:inline-block; height:6px; border-radius: 3px; background: var(--line); vertical-align: middle; min-width: 40px; }
.bar .fill { display:inline-block; height:6px; border-radius: 3px; background: var(--blue); }
details { margin-top:.5rem; }
summary { cursor:pointer; color: var(--muted); font-size:.8rem; }
pre { background:#0b0f14; border:1px solid var(--line); border-radius:8px; padding:.8rem 1rem;
      color:#c9d1d9; overflow:auto; font-size:.78rem; line-height:1.55; margin: .5rem 0 0; }
.tag { display:inline-block; padding:1px 6px; border-radius:4px; font-size:.72rem;
       background:#21262d; color:#c9d1d9; margin-right: 4px; }
.empty { color:var(--muted); font-style: italic; padding: .5rem 0; }
.brand { color: var(--pink); font-weight: 700; letter-spacing: .06em; }
footer { color: var(--muted); font-size:.78rem; padding: 1rem 2rem; text-align: center; }
"""


def _pill(text, cls):
    return f'<span class="pill {cls}">{html.escape(text)}</span>'


def _row(r, maxms):
    if r.error or r.status >= 500:
        cls = "err"
    elif r.warnings:
        cls = "warn"
    elif r.status:
        cls = "ok"
    else:
        cls = "info"
    warns = " ".join(f'<span class="tag">{html.escape(w)}</span>' for w in r.warnings)
    width = int(min(100, 100 * r.ms / max(maxms, 1)))
    return (
        f'<tr><td>{_pill(r.role.upper(), "info")}</td>'
        f'<td><span class="role">{html.escape(r.method)}</span></td>'
        f'<td class="url">{html.escape(r.url)}</td>'
        f'<td>{_pill(str(r.status or "—"), cls)}</td>'
        f'<td><span class="bar"><span class="fill" style="width:{width}%"></span></span> {r.ms} ms</td>'
        f'<td>{warns}{html.escape(r.error)}</td></tr>'
    )


def _write_report(path, results, errors, base, seconds):
    # Assets are hidden from the main table unless one broke — 100+ rows of "img
    # 200" is noise. They still count toward pass/fail totals and the asset tile.
    assets    = [r for r in results if r.role == "asset"]
    non_asset = [r for r in results if r.role != "asset"]
    broken_assets = [a for a in assets if a.error or (a.status and a.status >= 400)]
    displayed = non_asset + broken_assets

    total  = len(results)
    passed = sum(1 for r in results if not r.error and r.status and r.status < 400 and not r.warnings)
    warned = sum(1 for r in results if r.warnings and not r.error and (not r.status or r.status < 500))
    failed = sum(1 for r in results if r.error or (r.status and r.status >= 500))
    maxms  = max((r.ms for r in displayed), default=1)
    displayed.sort(key=lambda r: (0 if r.error or r.status >= 500 else 1 if r.warnings else 2, -r.ms))
    results = displayed  # what actually renders in the table

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = "\n".join(_row(r, maxms) for r in results) or '<tr><td class="empty" colspan="6">no requests</td></tr>'
    err_html = ""
    if errors:
        err_html = "\n".join(
            f'<details><summary>[{e.get_level_display()}] '
            f'{html.escape(e.message[:120])} · seen {e.count}x · {e.last_seen:%H:%M:%S}</summary>'
            f'<pre>{html.escape(e.traceback or "(no stack)")}</pre></details>'
            for e in errors
        )
    else:
        err_html = '<p class="empty">No ErrorLog rows written during this run.</p>'

    with open(path, "w", encoding="utf-8") as f:
        f.write(f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Smoke report — {html.escape(base)}</title>
<style>{_CSS}</style></head><body>
<header>
  <h1>Smoke report <span class="brand">· Falfruit</span></h1>
  <div class="sub">{html.escape(base)} · ran in {seconds:.1f}s · {html.escape(now)}</div>
</header>
<div class="grid">
  <div class="stat"><div class="n">{total}</div><div class="l">Requests</div></div>
  <div class="stat"><div class="n ok">{passed}</div><div class="l">Passed</div></div>
  <div class="stat"><div class="n warn">{warned}</div><div class="l">Warnings</div></div>
  <div class="stat"><div class="n err">{failed}</div><div class="l">Failed</div></div>
  <div class="stat"><div class="n">{maxms} ms</div><div class="l">Slowest</div></div>
  <div class="stat"><div class="n">{len(assets)}</div><div class="l">Assets checked</div>
    <div style="color:var(--muted);font-size:.72rem;margin-top:.15rem;">
      {len(broken_assets)} broken</div></div>
</div>
<main>
  <section>
    <h2>Requests <span class="sub" style="font-weight:400">(sorted worst first)</span></h2>
    <table>
      <thead><tr><th>Role</th><th>Method</th><th>URL</th><th>Status</th><th>Time</th><th>Notes</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </section>
  <section>
    <h2>Server exceptions logged during this run</h2>
    {err_html}
  </section>
</main>
<footer>Generated by <span class="brand">manage.py crawl_smoke</span></footer>
</body></html>""")
