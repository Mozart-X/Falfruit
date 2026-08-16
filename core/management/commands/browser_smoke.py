"""
Deep browser scan: real Chromium walks every important page as anon, user,
and admin — desktop and mobile — clicks the flows that matter, and prints
every finding to stdout with [OK]/[WARN]/[FAIL] prefixes.

No manual analysis loop. Run it, read the output, fix what shows up.

Usage:
    # dev server in one terminal
    python manage.py runserver 8009

    # in another
    python manage.py browser_smoke \\
        --url http://127.0.0.1:8009 \\
        --user 9800000001 --user-pass smokepass1 \\
        --admin smokeadmin --admin-pass 'SmokeAdm1n!'

Exit code = number of FAILs, so a CI step can gate on it.
"""
import io
import re
import sys
import time
from django.core.management.base import BaseCommand, CommandError

# Windows console defaults to cp1252 and crashes on box-drawing / arrows /
# em-dashes that Playwright and our messages love to print. Force UTF-8.
try:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass


class R:
    """Colour + counter for the printed findings."""
    def __init__(self):
        self.ok = 0; self.warn = 0; self.fail = 0
    def _p(self, tag, msg): print(f"{tag}  {msg}"); sys.stdout.flush()
    def OK(self, msg):   self.ok   += 1; self._p("[OK]  ", msg)
    def WARN(self, msg): self.warn += 1; self._p("[WARN]", msg)
    def FAIL(self, msg): self.fail += 1; self._p("[FAIL]", msg)
    def total(self):     return self.ok + self.warn + self.fail


class Command(BaseCommand):
    help = "Real-browser smoke scan (Playwright headless Chromium)."

    def add_arguments(self, parser):
        parser.add_argument("--url", default="http://127.0.0.1:8009")
        parser.add_argument("--user", help="Customer username (phone).")
        parser.add_argument("--user-pass")
        parser.add_argument("--admin")
        parser.add_argument("--admin-pass")
        parser.add_argument("--screens", default="smoke_screens",
                            help="Directory for per-page screenshots.")
        parser.add_argument("--static-only", action="store_true",
                            help="Run only the no-browser source/static checks. "
                                 "Safe on a production server with no Playwright.")
        parser.add_argument("--devices", default="all",
                            choices=["all", "mobile", "quick", "desktop"],
                            help="all = desktop + 8 handhelds (default); "
                                 "mobile = handhelds only; "
                                 "quick = 3 key phones; desktop = desktop only.")

    def handle(self, *args, **opts):
        # The STATIC scans need no browser at all. They used to sit behind the
        # Playwright import, so on a server without Playwright the whole command
        # aborted and printed nothing — which looked like "no findings" when run
        # through grep. The static half is the half that matters on production
        # (is the served stylesheet the one I shipped?), so it runs first and
        # unconditionally.
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            sync_playwright = None

        # Clear rate-limit cache keys before we start hammering the login form
        # from two viewports — otherwise the second pass hits the 5/15min cap.
        from django.core.cache import cache
        cache.clear()

        import os
        # Playwright runs an event loop under the hood, and Django's async-safety
        # guard treats every ORM call from inside that loop as a policy violation.
        # This command is a dev-time smoke test, not a production request handler,
        # so opt in to the escape hatch before we do any ORM work.
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"

        os.makedirs(opts["screens"], exist_ok=True)
        self.screens_dir = opts["screens"]

        base = opts["url"].rstrip("/")
        r = R()

        # Static source scan first — no browser needed, covers every template
        # on disk including pages the crawler never visits.
        print("====== STATIC SOURCE SCAN (no browser) ======")
        self._tpl_cache = None
        self._scan_template_sources(r)      # multi-line {# #} leaks
        self._scan_static_refs(r)           # {% static %} -> missing file
        self._scan_url_and_include_refs(r)  # {% url %} / include / extends
        self._scan_orphan_onclick(r)        # onclick -> undefined JS function
        self._scan_css_media_overrides(r)   # later wider @media shadowing
        self._scan_static_freshness(r)      # collected css/js vs source
        self._scan_site_url_config(r)       # SITE_URL vs ALLOWED_HOSTS
        self._scan_autofocus(r)             # phone keyboard opens on load
        self._scan_dead_models(r)           # admin-registered but unused
        self._scan_admin_visibility(r)      # staff can't see a registered model
        self._scan_missing_migrations(r)    # makemigrations --check

        if opts.get("static_only"):
            print(f"\n====== SUMMARY  {r.ok} OK  {r.warn} WARN  {r.fail} FAIL  "
                  f"({r.total()} checks, static only) ======")
            sys.exit(min(r.fail, 250))

        if sync_playwright is None:
            r.WARN("[browser] Playwright is not installed here, so the 9-device "
                   "browser sweep was SKIPPED. The static scan above still ran. "
                   "To enable it: pip install playwright && python -m playwright "
                   "install chromium webkit")
            print(f"\n====== SUMMARY  {r.ok} OK  {r.warn} WARN  {r.fail} FAIL  "
                  f"({r.total()} checks, static only — no browser) ======")
            sys.exit(min(r.fail, 250))

        with sync_playwright() as pw:
            devices  = self._device_matrix(pw, opts)
            engines  = {}          # engine name -> launched browser
            for dev in devices:
                eng = dev["engine"]
                if eng not in engines:
                    try:
                        engines[eng] = getattr(pw, eng).launch()
                    except Exception as e:
                        r.WARN(f"[engine] {eng} unavailable, skipping its devices "
                               f"({str(e).splitlines()[0][:70]}). "
                               f"Install with: python -m playwright install {eng}")
                        engines[eng] = None
                browser = engines[eng]
                if browser is None:
                    continue

                label = f"{dev['name']} [{eng}]"
                print(f"\n====== {label.upper()}  "
                      f"{dev['viewport']['width']}x{dev['viewport']['height']} "
                      f"@{dev['dsf']}x {'touch' if dev['touch'] else 'mouse'} ======")

                for motion in dev["motions"]:
                    tag = dev["name"] if motion == "no-preference" \
                          else f"{dev['name']}+reduce-motion"
                    ctx_kwargs = dict(
                        viewport=dev["viewport"],
                        user_agent=dev["ua"],
                        device_scale_factor=dev["dsf"],
                        is_mobile=dev["mobile"],
                        has_touch=dev["touch"],
                        ignore_https_errors=True,
                        reduced_motion=motion,
                        locale="en-NP",
                        timezone_id="Asia/Kathmandu",
                    )
                    if eng == "webkit":
                        # WebKit ignores is_mobile; passing it raises.
                        ctx_kwargs.pop("is_mobile")
                    ctx = browser.new_context(**ctx_kwargs)
                    self._run_one_pass(browser, ctx, base, r, tag, opts,
                                       device=dev)
                    ctx.close()
            for b in engines.values():
                if b:
                    b.close()

        print(f"\n====== SUMMARY  {r.ok} OK  {r.warn} WARN  {r.fail} FAIL  ({r.total()} checks) ======")
        sys.exit(min(r.fail, 250))

    # ── device matrix ────────────────────────────────────────────────────────
    _IOS_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
               "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
               "Mobile/15E148 Safari/604.1")
    _IPAD_UA = ("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
                "Mobile/15E148 Safari/604.1")
    _ANDROID_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/151.0.0.0 Mobile Safari/537.36")
    _SAMSUNG_UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911B) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/151.0.0.0 Mobile Safari/537.36")
    _DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/151.0 Safari/537.36")

    def _device_matrix(self, pw, opts):
        """
        Real handheld profiles, not just narrow desktop windows. Each carries
        touch, device-pixel-ratio and the mobile flag so CSS hover/pointer
        media queries and tap behaviour resolve the way they do on a phone.

        iOS entries run on WEBKIT — Safari's actual engine — because the bugs
        that break checkout on iPhones (100vh, safe-area insets, input auto-
        zoom, -webkit- prefixes) do not reproduce in Chromium.
        """
        D = lambda name, engine, w, h, dsf, ua, motions, safe=False, order=False: {
            "name": name, "engine": engine,
            "viewport": {"width": w, "height": h},
            "dsf": dsf, "ua": ua, "mobile": True, "touch": True,
            "motions": motions, "notched": safe, "order_flow": order,
        }
        both = ("no-preference", "reduce")
        one  = ("no-preference",)

        phones = [
            # ── Apple (WebKit = real Safari) ────────────────────────────────
            D("iphone-se",       "webkit", 375, 667, 2, self._IOS_UA, both, order=True),
            D("iphone-14",       "webkit", 390, 844, 3, self._IOS_UA, one,  safe=True),
            D("iphone-15-pro",   "webkit", 393, 852, 3, self._IOS_UA, both, safe=True, order=True),
            D("iphone-15-promax","webkit", 430, 932, 3, self._IOS_UA, one,  safe=True),
            D("ipad-mini",       "webkit", 744, 1133, 2, self._IPAD_UA, one),
            # ── Android (Chromium = real Chrome) ────────────────────────────
            D("pixel-8",         "chromium", 412, 915, 2.6, self._ANDROID_UA, both, order=True),
            D("galaxy-s23",      "chromium", 360, 780, 3, self._SAMSUNG_UA, one, order=True),
            D("android-small",   "chromium", 320, 658, 2, self._ANDROID_UA, one),
        ]
        desktop = [{
            "name": "desktop", "engine": "chromium",
            "viewport": {"width": 1280, "height": 800}, "dsf": 1,
            "ua": self._DESKTOP_UA, "mobile": False, "touch": False,
            "motions": one, "notched": False, "order_flow": False,
        }]

        mode = (opts.get("devices") or "all").lower()
        if mode == "mobile":
            return phones
        if mode == "quick":
            return [d for d in phones if d["name"] in
                    ("iphone-15-pro", "pixel-8", "galaxy-s23")]
        if mode == "desktop":
            return desktop
        return desktop + phones

    def _run_one_pass(self, browser, ctx, base, r, kind, opts, device=None):
        # Wire up console + network capture on every new page.
        self._install_page_hooks(ctx, r, kind)

        # ── ANONYMOUS SWEEP ──────────────────────────────────────────
        anon = ctx.new_page()
        self._scan_home(anon, base, r, kind)
        # +reduce-motion passes only need to verify the motion invariants —
        # no point re-running the full 40-check crawl in every mode.
        if "reduce-motion" not in kind:
            for path in ("/about/", "/info/", "/contact/", "/vacancy/",
                         "/login/", "/register/", "/forgot-password/"):
                self._scan_generic(anon, base + path, r, kind, name=path)
            self._scan_register_layout(anon, base, r)
            self._scan_filter_tabs(anon, base, r, kind)
            self._scan_cart_drawer(anon, base, r, kind)
            self._scan_forgot_flow(anon, base, r, kind, opts.get("user"))
            self._scan_form_validation(anon, base, r, kind)
            self._scan_animations(anon, base, r, kind)
            self._scan_orphan_save_buttons(anon, base, r, kind)
            self._scan_radio_tab_visibility(anon, base, r, kind, "/forgot-password/")
            self._scan_csrf_failure_wired(anon, base, r, kind)
            self._scan_orphaned_admin_content(anon, base, r, kind)
            self._scan_css_independence(ctx, base, r, kind)
            # ── HANDHELD-ONLY HAZARDS on the pages that carry the order ──
            for mpath in ("/", "/login/", "/register/", "/forgot-password/", "/info/"):
                self._scan_mobile_hazards(anon, base, r, kind, mpath, device)
            self._scan_order_flow_mobile(anon, base, r, kind, device)
            self._scan_landscape(anon, base, r, kind, device)
            # Crawl every internal link from home + about; dedupe across pages
            # via self._checked_links, so this stays O(unique-URLs) not O(pages).
            if self._goto(anon, base + "/"):
                anon.wait_for_timeout(600)
                self._scan_internal_links(anon, base, r, kind, "home links")
            if self._goto(anon, base + "/about/"):
                anon.wait_for_timeout(400)
                self._scan_internal_links(anon, base, r, kind, "about links")
            # Verify the about-page marquee is actively animating (its own
            # class, separate from the homepage marquee — was paused by
            # prefers-reduced-motion until this commit).
            if self._goto(anon, base + "/about/"):
                anon.wait_for_timeout(800)
                stuck = anon.evaluate("""async () => {
                  const inner = document.querySelector('.about-marquee__track');
                  if (!inner) return {missing: true};
                  const t1 = getComputedStyle(inner).transform;
                  await new Promise(r => setTimeout(r, 600));
                  const t2 = getComputedStyle(inner).transform;
                  return {stuck: t1 === t2, play: getComputedStyle(inner).animationPlayState};
                }""")
                if stuck.get("missing"):
                    r.WARN(f"[/about/] no .about-marquee__track element found ({kind})")
                elif stuck.get("stuck"):
                    r.FAIL(f"[/about/] .about-marquee__track NOT sliding (play={stuck['play']}, {kind})")
                else:
                    r.OK(f"[/about/] .about-marquee__track is actively sliding ({kind})")
        anon.close()

        if "reduce-motion" in kind:
            return   # skip logged-in/admin sweeps for the motion-only variant

        # ── LOGGED-IN CUSTOMER ───────────────────────────────────────
        if opts.get("user") and opts.get("user_pass"):
            upage = ctx.new_page()
            if self._login_customer(upage, base, opts["user"], opts["user_pass"], r):
                self._scan_generic(upage, base + "/dashboard/", r, kind, name="/dashboard/")
                self._scan_cart_flow(upage, base, r, kind)
                self._scan_dashboard_panels(upage, base, r, kind)
                # Also verify orphan-save-btn on the dashboard (each panel).
                if self._goto(upage, base + "/dashboard/"):
                    upage.wait_for_timeout(400)
                    self._scan_orphan_save_buttons(upage, base, r, f"{kind} dashboard-orders")
                    # Open profile + password panels to check their forms too.
                    for panel in ("profile", "password", "reset"):
                        try:
                            upage.locator(f'.dash-nav-item[data-nav="{panel}"]').click(timeout=2000)
                            upage.wait_for_timeout(200)
                            self._scan_orphan_save_buttons(upage, base, r, f"{kind} dashboard-{panel}")
                        except Exception:
                            pass
            upage.close()

        # ── ADMIN SWEEP ──────────────────────────────────────────────
        if opts.get("admin") and opts.get("admin_pass"):
            apage = ctx.new_page()
            if self._login_admin(apage, base, opts["admin"], opts["admin_pass"], r):
                self._scan_admin(apage, base, r, kind)
            apage.close()

    # ── page hooks (console + network) ───────────────────────────────────────
    def _install_page_hooks(self, ctx, r, viewport_kind):
        # Every page opened in this context automatically gets these listeners.
        def on_page(page):
            page.on("pageerror", lambda e:
                    r.FAIL(f"[JS EXCEPTION on {page.url or '(pre-nav)'}] {str(e).splitlines()[0][:200]}"))
            page.on("console", lambda msg:
                    r.WARN(f"[console.{msg.type} @ {page.url or '(pre-nav)'}] {msg.text[:200]}")
                    if msg.type == "error" and "favicon" not in (msg.text or "").lower() else None)
            page.on("response", lambda resp: (
                    r.FAIL(f"[HTTP {resp.status} on {resp.url}] linked from {page.url}")
                    if resp.status >= 500
                    else r.WARN(f"[HTTP 404 on {resp.url}] linked from {page.url}")
                    if resp.status == 404
                    else None))
        ctx.on("page", on_page)

    # ── scans ────────────────────────────────────────────────────────────────
    def _goto(self, page, url):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            return True
        except Exception as e:
            return False

    def _scan_generic(self, page, url, r, kind, name):
        if not self._goto(page, url):
            r.FAIL(f"[{name}] page didn't load")
            return
        page.wait_for_timeout(400)
        # Ten-check DOM health audit on every visited page (images, dup ids,
        # csrf, a11y names, dead anchors, meta, button-type, form labels,
        # touch targets on mobile).
        self._audit_page_health(page, r, kind, name)
        title = page.title() or ""
        if not title:
            r.WARN(f"[{name}] empty <title>")
        h1_count = page.locator("h1").count()
        # /login/ and /register/ have h1s; /godpanel/login/ doesn't. Anonymous
        # public pages must have exactly 1.
        if "/godpanel" not in url and h1_count != 1:
            r.WARN(f"[{name}] {h1_count} <h1> tags (expected 1)")
        # horizontal scroll = layout leaking out of the viewport
        overflow = page.evaluate("""() => {
          const sw = document.documentElement.scrollWidth;
          const cw = document.documentElement.clientWidth;
          if (sw <= cw) return null;
          // Walk the DOM and report the widest offenders past the viewport edge.
          const culprits = [];
          document.querySelectorAll('*').forEach(el => {
            const b = el.getBoundingClientRect();
            if (b.right > cw + 1) {
              culprits.push({
                tag: el.tagName.toLowerCase(),
                cls: (el.className && String(el.className).slice(0, 60)) || '',
                id:  el.id || '',
                right: Math.round(b.right),
                width: Math.round(b.width),
              });
            }
          });
          culprits.sort((a, b) => b.right - a.right);
          return {sw, cw, top: culprits.slice(0, 3)};
        }""")
        if overflow:
            top = ", ".join(f"<{c['tag']}{'.'+c['cls'].split(' ')[0] if c['cls'] else ''}{'#'+c['id'] if c['id'] else ''} right={c['right']}>"
                            for c in overflow["top"])
            r.FAIL(f"[{name}] horizontal scroll ({overflow['sw']}px > {overflow['cw']}px); widest: {top}")
        else:
            r.OK(f"[{name}] loaded, title OK, no horizontal scroll ({kind})")

        # ── Nav visibility invariant: the navbar must render CONTRAST against
        # whatever's under it at page load. On pages with no dark hero, a
        # transparent nav paints white text on the page's own white background,
        # which is what happens when scroll.js forgets to add .scrolled. Bug
        # the user reported today after the F11 fix.
        nav_state = page.evaluate("""() => {
          const nav = document.getElementById('navbar');
          if (!nav) return null;
          const cs = getComputedStyle(nav);
          // Sample the first solid pixel directly UNDER the nav bar. If
          // that background is light AND the nav has no background of its
          // own, users can't read the nav.
          const rect = nav.getBoundingClientRect();
          let underEl = document.elementFromPoint(
              rect.left + rect.width / 2,
              rect.bottom + 8
          );
          const underCS = underEl ? getComputedStyle(underEl) : null;
          function toRgb(s) {
            const m = (s||'').match(/rgba?\\(([\\d.]+),\\s*([\\d.]+),\\s*([\\d.]+)(?:,\\s*([\\d.]+))?\\)/);
            return m ? {r:+m[1], g:+m[2], b:+m[3], a: m[4]?+m[4]:1} : null;
          }
          // Walk up looking for a solid background colour. Anything with a
          // background-IMAGE (hero photo/video), or an <img>/<video> ancestor,
          // or a dark overlay counts as "not a plain white background" — in
          // those cases we can't reliably know contrast from color alone, so
          // don't flag. The bug we're catching is the plain-page case where
          // the nav paints white text on the page's own white body.
          function walkBg(el) {
            for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
              const s = getComputedStyle(n);
              if (s.backgroundImage && s.backgroundImage !== 'none') return {hasImage: true};
              if (['IMG','VIDEO','PICTURE'].includes(n.tagName)) return {hasImage: true};
              // an <img> child positioned as a hero background (e.g. .page-hero-bg-img)
              if (n.querySelector && n.querySelector(':scope > img, :scope > video')) return {hasImage: true};
              const c = toRgb(s.backgroundColor);
              if (c && c.a > 0.05) return c;
            }
            return {r:255, g:255, b:255, a:1};
          }
          const navBg   = toRgb(cs.backgroundColor);
          const under   = underEl ? walkBg(underEl) : {r:255,g:255,b:255,a:1};
          const isTransparent = !navBg || navBg.a < 0.05;
          if (under.hasImage) return {ok: true, reason: 'hero image/video under nav'};
          const brightness = (under.r * 0.299 + under.g * 0.587 + under.b * 0.114);
          return {isTransparent, brightness: Math.round(brightness)};
        }""")
        if nav_state and not nav_state.get("ok") and nav_state.get("isTransparent") and nav_state.get("brightness", 0) > 200:
            r.FAIL(f"[{name}] nav is transparent over light bg (brightness={nav_state['brightness']}) — nav text invisible ({kind})")

        # ── On mobile viewports, the hamburger must be visible AND clickable.
        if kind != "desktop":
            hb = page.evaluate("""() => {
              const el = document.querySelector('.hamburger');
              if (!el) return null;
              const cs = getComputedStyle(el);
              const b = el.getBoundingClientRect();
              return {
                display: cs.display,
                visibility: cs.visibility,
                w: Math.round(b.width), h: Math.round(b.height),
                spans: [...el.querySelectorAll('span')].map(s => {
                  const c = getComputedStyle(s).backgroundColor;
                  return c;
                }),
              };
            }""")
            if not hb:
                r.WARN(f"[{name}] no .hamburger element on mobile ({kind})")
            elif hb["display"] == "none" or hb["w"] == 0 or hb["h"] == 0:
                r.FAIL(f"[{name}] hamburger not shown on mobile (display={hb['display']}, {hb['w']}x{hb['h']}) ({kind})")

        # ── SEO invariants (skip pages that ask crawlers NOT to index them:
        # login, register, forgot-password, dashboard, admin all opt-out).
        indexable = page.evaluate("""() => {
          const m = document.querySelector('meta[name="robots"]');
          const c = (m && m.content || '').toLowerCase();
          return !(c.includes('noindex') || c.includes('nofollow'));
        }""")
        if indexable and "/godpanel" not in url:
            seo = page.evaluate("""() => {
              const q = s => document.querySelector(s);
              return {
                desc: (q('meta[name="description"]')||{}).content || '',
                ogT:  (q('meta[property="og:title"]')||{}).content || '',
                ogI:  (q('meta[property="og:image"]')||{}).content || '',
                can:  (q('link[rel="canonical"]')||{}).href       || '',
              };
            }""")
            if not seo["desc"]:  r.WARN(f"[{name}] no meta description")
            if not seo["can"]:   r.WARN(f"[{name}] no canonical link")
            if not seo["ogT"]:   r.WARN(f"[{name}] no og:title")
            if not seo["ogI"]:   r.WARN(f"[{name}] no og:image")

        # ── a11y quick pass: inputs without any accessible name.
        # Skips: hidden/csrf/submit/button/reset/image, inputs already wrapped
        # in a <label> or targeted by one, and inputs inside HIDDEN modals
        # (those are pointer-events:none until opened — flagging them creates
        # noise for every page that embeds the cart drawer / feedback modal).
        bad_inputs = page.evaluate("""() => {
          const skips = ('hidden submit button reset image').split(' ');
          const isVisible = el => {
            for (let n = el; n && n !== document.body; n = n.parentElement) {
              const cs = getComputedStyle(n);
              if (cs.display === 'none' || cs.visibility === 'hidden') return false;
              // treat closed inline-style modals (display:none via style="") as hidden
              if (n.style && n.style.display === 'none') return false;
            }
            return true;
          };
          const out = [];
          document.querySelectorAll('input,textarea,select').forEach(el => {
            if (skips.includes(el.type)) return;
            if (!isVisible(el)) return;
            if (el.getAttribute('aria-label')) return;
            if (el.getAttribute('aria-labelledby')) return;
            if (el.closest('label')) return;
            const id = el.id;
            if (id && document.querySelector(`label[for="${id}"]`)) return;
            // A placeholder is not a label per WCAG, but it's better than nothing —
            // don't flag if there's at least a placeholder to hint at purpose.
            if (el.getAttribute('placeholder')) return;
            out.push({
              tag: el.tagName.toLowerCase(),
              type: el.type || '',
              name: el.name || '',
              id:   el.id || '',
            });
          });
          return out;
        }""")
        if bad_inputs:
            preview = ", ".join(
                f"{b['tag']}[{'name='+b['name'] if b['name'] else 'id='+b['id']}]"
                for b in bad_inputs[:3]
            )
            r.WARN(f"[{name}] {len(bad_inputs)} form field(s) with no accessible label: {preview}")

        # ── Mobile tap-target check: WCAG 2.5.5 asks for >=24x24 (level AA).
        # WCAG explicitly exempts "Inline: The target is in a sentence or block
        # of text" — so an <a> in flowing paragraph text is fine. We only flag:
        #   * buttons and submit/button inputs
        #   * anchors that are role=button or have a `btn-`-style class
        #   * anchors inside a nav / navigation list (menu-shaped)
        # An in-content link with no button styling is skipped.
        if kind == "mobile":
            tiny = page.evaluate("""() => {
              const BTN_CLASS = /(^|\\s)(btn-|dash-|auth-submit|cart-|reach2-|loc-btn|discovery-|filter-tab|nav-cta)/;
              const isNavContext = el => {
                for (let n = el.parentElement; n && n !== document.body; n = n.parentElement) {
                  if (n.tagName === 'NAV') return true;
                  if (['UL','OL'].includes(n.tagName) && n.classList.length === 0 && n.parentElement && n.parentElement.tagName === 'NAV') return true;
                  const cls = String(n.className || '');
                  if (/(^|\\s)(auth-links|footer-col|dash-nav|reach2-grid|loc-actions|filter-tabs)/.test(cls)) return true;
                }
                return false;
              };
              const out = [];
              document.querySelectorAll('button, input[type=submit], input[type=button], [role=button]').forEach(el => {
                const b = el.getBoundingClientRect();
                if (b.width === 0 || b.height === 0 || el.offsetParent === null) return;
                if (b.width < 24 || b.height < 24) {
                  out.push({tag: el.tagName.toLowerCase(), w: Math.round(b.width), h: Math.round(b.height),
                            txt: (el.textContent||'').trim().slice(0, 24)});
                }
              });
              document.querySelectorAll('a').forEach(el => {
                const b = el.getBoundingClientRect();
                if (b.width === 0 || b.height === 0 || el.offsetParent === null) return;
                if (b.width >= 24 && b.height >= 24) return;
                // Only flag anchors that visually behave as buttons / menu items
                const looksLikeButton = BTN_CLASS.test(el.className || '') || el.getAttribute('role') === 'button';
                if (!looksLikeButton && !isNavContext(el)) return;
                out.push({tag: 'a', w: Math.round(b.width), h: Math.round(b.height),
                          txt: (el.textContent||'').trim().slice(0, 24)});
              });
              return out;
            }""")
            if tiny:
                pv = "; ".join(f"{t['tag']} {t['w']}x{t['h']}px \"{t['txt']}\"" for t in tiny[:3])
                r.WARN(f"[{name}] {len(tiny)} tiny tap target(s): {pv}")

        # ── Screenshot for the record ────────────────────────────────────────
        safe = re.sub(r"[^a-z0-9]+", "_", name.strip("/").lower()) or "home"
        try:
            page.screenshot(path=f"{self.screens_dir}/{safe}__{kind}.png", full_page=False)
        except Exception:
            pass

    def _scan_home(self, page, base, r, kind):
        if not self._goto(page, base + "/"):
            r.FAIL("[/] home didn't load")
            return
        page.wait_for_timeout(1500)  # let hero + slideshow settle

        m = page.evaluate("""() => {
          const marquee = document.querySelector('.marquee-strip');
          const hero    = document.getElementById('hero');
          const cart    = document.getElementById('cart-bubble');
          const wa      = document.getElementById('wa-fab');
          const cards   = document.querySelectorAll('.product-card');
          return {
            marqueeH: marquee ? Math.round(marquee.getBoundingClientRect().height) : 0,
            marqueeDisplay: marquee ? getComputedStyle(marquee).display : 'missing',
            heroH: hero ? Math.round(hero.getBoundingClientRect().height) : 0,
            heroBg: hero ? getComputedStyle(hero).backgroundColor : 'missing',
            cartVisible: cart ? getComputedStyle(cart).display !== 'none' : false,
            waVisible:   wa   ? getComputedStyle(wa).display   !== 'none' : false,
            cards: cards.length,
            f11: document.body.classList.contains('f11-mode'),
          };
        }""")
        if m["marqueeH"] > 0 and m["marqueeDisplay"] != "none":
            # Confirm the marquee is actually MOVING, not just present. Read
            # the inner transform, wait ~600ms, read it again. Same value
            # means animation is paused (reduced-motion, tier-low, or a
            # broken keyframes ref).
            move = page.evaluate("""async () => {
              const inner = document.querySelector('.marquee-inner');
              if (!inner) return null;
              const t1 = getComputedStyle(inner).transform;
              await new Promise(r => setTimeout(r, 600));
              const t2 = getComputedStyle(inner).transform;
              return {t1, t2, playState: getComputedStyle(inner).animationPlayState};
            }""")
            if move and move["t1"] == move["t2"]:
                r.FAIL(f"[/] marquee visible but NOT sliding (transform stuck at {move['t1'][:40]}, play={move['playState']}, {kind})")
            else:
                r.OK(f"[/] marquee visible + sliding ({m['marqueeH']}px, {kind})")
        else:
            r.FAIL(f"[/] marquee hidden (display={m['marqueeDisplay']}, h={m['marqueeH']}, f11={m['f11']}, {kind})")
        if m["heroH"] > 0:
            r.OK(f"[/] hero rendered ({m['heroH']}px, bg={m['heroBg']}, {kind})")
        else:
            r.FAIL(f"[/] hero not rendered ({kind})")
        r.OK(f"[/] {m['cards']} product cards in DOM  cart={m['cartVisible']}  wa={m['waVisible']}")
        if m["f11"]:
            r.FAIL(f"[/] body.f11-mode set without real fullscreen — marquee will be hidden")

        # Scroll product grid into view, then verify visible product images actually
        # load. Lazy imgs that never became visible are excluded.
        page.evaluate("() => document.getElementById('products')?.scrollIntoView({block:'start'})")
        page.wait_for_timeout(1200)
        img_report = page.evaluate("""() => {
          const vh = innerHeight;
          const imgs = [...document.querySelectorAll('.product-card img')];
          const inView = imgs.filter(i => {
            const b = i.getBoundingClientRect();
            return b.bottom > -20 && b.top < vh + 20;
          });
          const loaded = inView.filter(i => i.complete && i.naturalWidth > 0);
          const broken = inView.filter(i => i.complete && i.naturalWidth === 0);
          return {
            inView: inView.length,
            loaded: loaded.length,
            broken: broken.length,
            firstBroken: broken[0]?.getAttribute('src') || null,
          };
        }""")
        if img_report["broken"] > 0:
            r.FAIL(f"[/] {img_report['broken']} product image(s) broken in viewport; first: {img_report['firstBroken']}")
        elif img_report["loaded"] > 0:
            r.OK(f"[/] {img_report['loaded']} product images loaded cleanly in viewport ({kind})")
        else:
            r.WARN(f"[/] no visible product images could be checked ({kind})")

    def _scan_register_layout(self, page, base, r):
        if not self._goto(page, base + "/register/"):
            return
        page.wait_for_timeout(400)
        m = page.evaluate("""() => {
          const cc  = document.querySelector('.auth-cc-select');
          const inp = document.querySelector('.auth-phone-input');
          return cc && inp ? {
            ccW: Math.round(cc.getBoundingClientRect().width),
            inpW: Math.round(inp.getBoundingClientRect().width),
          } : null;
        }""")
        if not m:
            r.WARN("[/register/] country/phone inputs not found")
        elif m["ccW"] >= m["inpW"]:
            r.FAIL(f"[/register/] country select ({m['ccW']}px) wider/equal to phone input ({m['inpW']}px)")
        else:
            r.OK(f"[/register/] country ({m['ccW']}px) narrower than phone input ({m['inpW']}px) ")

    def _scan_filter_tabs(self, page, base, r, kind):
        """Click each product filter tab and verify the visible card count changes."""
        if not self._goto(page, base + "/"):
            return
        page.wait_for_timeout(800)
        page.evaluate("() => document.getElementById('products')?.scrollIntoView({block:'start'})")
        page.wait_for_timeout(400)
        tabs = page.locator(".filter-tab").element_handles()
        if len(tabs) < 2:
            r.WARN(f"[/ filters] only {len(tabs)} filter tab(s) — expected >= 2")
            return
        counts = []
        for tab in tabs:
            try:
                tab.click()
                page.wait_for_timeout(300)
                visible = page.evaluate("""() => [...document.querySelectorAll('.product-card')]
                    .filter(c => c.style.display !== 'none').length""")
                counts.append(visible)
            except Exception:
                counts.append(None)
        distinct = len({c for c in counts if c is not None})
        if None in counts:
            r.WARN(f"[/ filters] {counts.count(None)}/{len(counts)} tabs errored on click ({kind})")
        elif distinct <= 1:
            r.WARN(f"[/ filters] all tabs show the same card count {counts} — filtering may be broken ({kind})")
        else:
            r.OK(f"[/ filters] {len(counts)} tabs cycle card counts {counts} ({kind})")

    def _scan_cart_drawer(self, page, base, r, kind):
        """Cart bubble opens the drawer; close button closes it."""
        if not self._goto(page, base + "/"):
            return
        page.wait_for_timeout(600)
        try:
            page.click("#cart-bubble", timeout=3000)
            page.wait_for_timeout(300)
        except Exception as e:
            r.WARN(f"[/ cart-drawer] couldn't click bubble: {str(e)[:120]}")
            return
        state = page.evaluate("""() => {
          const d = document.getElementById('cart-drawer');
          if (!d) return null;
          const cs = getComputedStyle(d);
          return {display: cs.display, opacity: cs.opacity, cls: d.className};
        }""")
        if state and state["display"] != "none" and float(state.get("opacity", "1")) > 0.5:
            r.OK(f"[/ cart-drawer] opens on bubble click ({kind})")
        else:
            r.FAIL(f"[/ cart-drawer] bubble click did not open drawer: {state} ({kind})")
        self._scan_cart_tools_row(page, r, kind)

    def _scan_cart_tools_row(self, page, r, kind):
        """
        The Estimated Bill and Promo toggles must sit on ONE row, be equal
        halves, and not ellipsis their labels.

        Written as a permanent check because getting it right depended on the
        zoom:0.9 ruler: media queries see ~0.8x the device width, so a 360px
        breakpoint silently stacked every iPhone. A future tweak to font size,
        padding or wording can re-break it invisibly.
        """
        try:
            # The caller leaves the drawer OPEN, and its backdrop swallows the
            # add-to-cart click. Close, add, then reopen.
            page.evaluate("() => { if (typeof closeCart === 'function') closeCart(false); }")
            page.wait_for_timeout(350)
            page.click(".btn-add-cart", timeout=3000)
            page.wait_for_timeout(400)
            page.click("#cart-bubble", timeout=3000)
            page.wait_for_timeout(500)
        except Exception:
            return  # nothing to add on this page; not a cart-layout problem

        m = page.evaluate("""() => {
          const bill = document.getElementById('cart-bill-toggle');
          const promo = document.getElementById('promo-toggle-btn');
          if (!bill || !promo) return null;
          if (getComputedStyle(bill).display === 'none') return {skip: true};
          const a = bill.getBoundingClientRect(), b = promo.getBoundingClientRect();
          const clip = id => { const e = document.getElementById(id);
            return e ? e.scrollWidth > e.clientWidth + 2 : false; };
          return {
            sameRow: Math.abs(a.top - b.top) < 6,
            stacked: Math.abs(a.top - b.top) >= 6,
            widthGap: Math.abs(a.width - b.width),
            narrow: window.innerWidth <= 270,
            clipped: clip('cart-bill-toggle-label') || clip('promo-toggle-label'),
          };
        }""")
        if not m or m.get("skip"):
            return

        if m["sameRow"]:
            r.OK(f"[/ cart-tools] bill + promo share one row ({kind})")
            if m["widthGap"] > 6:
                r.FAIL(f"[/ cart-tools] halves uneven by {m['widthGap']:.0f}px ({kind})")
        elif m["narrow"]:
            r.OK(f"[/ cart-tools] stacked below the 270px fallback ({kind})")
        else:
            r.FAIL(f"[/ cart-tools] toggles stacked on a {kind} that has room for a row")

        if m["clipped"]:
            r.FAIL(f"[/ cart-tools] a toggle label is ellipsised ({kind})")

    def _scan_forgot_flow(self, page, base, r, kind, phone_username):
        """End-to-end forgot-password: request OTP, read code from DB, submit reset."""
        if not phone_username:
            return  # need a real user account to reset
        if not self._goto(page, base + "/forgot-password/"):
            r.FAIL(f"[/forgot-password/] didn't load ({kind})")
            return
        try:
            page.check("input[name=channel][value=sms]")
            page.fill("input[name=destination]", phone_username)
            page.click("button.auth-submit-btn")
            page.wait_for_url(base + "/forgot-password/verify/", timeout=8000)
        except Exception as e:
            r.FAIL(f"[/forgot-password/] step 1 failed: {str(e).splitlines()[0][:160]} ({kind})")
            return
        # Read the freshly-created OTP straight from the DB, then finish the flow.
        from core.models import Otp
        otp = Otp.objects.filter(user__username=phone_username).order_by("-created_at").first()
        if not otp:
            r.FAIL(f"[/forgot-password/] no Otp row was created for {phone_username} ({kind})")
            return
        new_pw = "resetpass9"
        try:
            page.fill("input[name=code]",      otp.code)
            page.fill("input[name=password]",  new_pw)
            page.fill("input[name=password2]", new_pw)
            page.click("button.auth-submit-btn")
            page.wait_for_url(base + "/dashboard/", timeout=8000)
        except Exception as e:
            landed = page.url
            err = ""
            try:
                el = page.locator(".auth-error").first
                if el.count(): err = el.inner_text(timeout=500).strip()[:100]
            except Exception:
                pass
            r.FAIL(f"[/forgot-password/verify/] failed at {landed}"
                   f"{' — ' + err if err else ''} ({str(e).splitlines()[0][:100]}) ({kind})")
            return
        # Reset the user's password BACK so subsequent runs still work.
        from django.contrib.auth.models import User
        u = User.objects.get(username=phone_username)
        u.set_password("smokepass1"); u.save()
        r.OK(f"[/forgot-password/] full OTP flow succeeded, password rotated + restored ({kind})")

    def _scan_form_validation(self, page, base, r, kind):
        """Submit login and register with junk — expect 4xx handling, not 500."""
        # Register: submit empty form, expect an inline error message.
        if not self._goto(page, base + "/register/"):
            return
        try:
            page.click("button.auth-submit-btn")
            page.wait_for_timeout(500)
        except Exception:
            return
        err = page.locator(".auth-error").count()
        if err == 0 and page.url.endswith("/register/"):
            r.WARN(f"[/register/] empty submit stayed on page but showed no visible error ({kind})")
        elif err > 0:
            r.OK(f"[/register/] empty submit shows error ({kind})")
        # (Don't smash the login form here — we're rate-limit sensitive.)

    def _scan_animations(self, page, base, r, kind):
        """
        Generic animation-liveness check. For every DOM element with a running
        CSS animation, read its transform, wait, read again — same value means
        the animation is paused. Catches every "brand marquee stopped sliding"
        style regression class in one sweep, not just the two named marquees.
        """
        if not self._goto(page, base + "/"):
            return
        page.wait_for_timeout(600)
        stuck = page.evaluate("""async () => {
          const running = [...document.querySelectorAll('*')].filter(el => {
            const cs = getComputedStyle(el);
            return cs.animationName && cs.animationName !== 'none'
                   && cs.animationPlayState === 'running'
                   && cs.animationIterationCount === 'infinite';
          });
          const before = running.map(el => ({el, t: getComputedStyle(el).transform}));
          await new Promise(r => setTimeout(r, 500));
          return before.filter(b => getComputedStyle(b.el).transform === b.t)
                       .map(b => ({tag: b.el.tagName.toLowerCase(),
                                   cls: (b.el.className || '').toString().slice(0,60)}));
        }""")
        for s in stuck:
            r.FAIL(f"[animation] {s['tag']}.{s['cls'].split(' ')[0]} shows animation-play-state:running but transform is stuck ({kind})")
        if not stuck:
            r.OK(f"[animation] every infinite-animation element is actively moving ({kind})")

    def _scan_orphan_save_buttons(self, page, base, r, kind):
        """
        A visible button/submit labelled Save / Update / Submit / Send that is
        NOT inside a <form> and has no onclick handler is almost certainly dead.
        Catches the class of bug "there is a save button that does nothing".
        """
        try:
            page.wait_for_load_state("domcontentloaded", timeout=3000)
        except Exception:
            pass
        try:
            orphans = page.evaluate("""() => {
              const words = /^(save|update|submit|send|apply|confirm|change)/i;
              const out = [];
              document.querySelectorAll('button, input[type=submit]').forEach(el => {
                if (el.offsetParent === null) return;                       // hidden
                const b = el.getBoundingClientRect();
                if (b.width === 0 || b.height === 0) return;
                const txt = (el.textContent || el.value || '').trim();
                if (!words.test(txt)) return;
                if (el.closest('form')) return;                             // inside a form
                if (el.getAttribute('onclick')) return;                     // has inline handler
                out.push({tag: el.tagName.toLowerCase(), txt: txt.slice(0, 30)});
              });
              return out;
            }""")
        except Exception:
            # Page navigated mid-scan (e.g. right after a form submit) — skip.
            return
        for o in orphans:
            r.FAIL(f"[orphan-btn] visible {o['tag']} '{o['txt']}' isn't inside a <form> and has no onclick — dead button ({kind})")

    def _scan_radio_tab_visibility(self, page, base, r, kind, path):
        """
        For every group of same-name radio inputs wrapped in a <label>, click
        each option and verify the wrapping label (or its direct span child)
        looks visually different from the un-selected siblings. Catches the
        class where a radio tab-bar is selected in the DOM but nothing on
        screen tells the user which option is active.
        """
        if not self._goto(page, base + path):
            return
        page.wait_for_timeout(400)
        result = page.evaluate("""async () => {
          const sleep = ms => new Promise(r => setTimeout(r, ms));
          const radios = [...document.querySelectorAll('input[type=radio][name]')];
          const groups = {};
          for (const r of radios) {
            const lbl = r.closest('label');
            if (!lbl) continue;
            const b = lbl.getBoundingClientRect();
            if (b.width < 8 || b.height < 8) continue;   // hidden / off-screen
            (groups[r.name] ||= []).push({input: r, label: lbl});
          }
          const styleSig = el => {
            const s = getComputedStyle(el);
            const span = el.querySelector(':scope > span');
            const ss = span ? getComputedStyle(span) : null;
            return [s.background, s.color, s.borderColor, s.boxShadow,
                    ss && ss.background, ss && ss.color,
                    ss && ss.borderColor, ss && ss.boxShadow].join('|');
          };
          const failures = [];
          for (const name of Object.keys(groups)) {
            const items = groups[name];
            if (items.length < 2) continue;
            const sigs = [];
            for (const it of items) {
              it.input.checked = true;
              it.input.dispatchEvent(new Event('change', {bubbles: true}));
              it.input.click();
              await sleep(80);
              sigs.push(styleSig(it.label));
            }
            const uniq = new Set(sigs);
            if (uniq.size < 2) {
              failures.push({name, count: items.length});
            }
          }
          return failures;
        }""")
        for f in result:
            r.FAIL(
                f"[{path}] radio group name='{f['name']}' ({f['count']} options): "
                f"selected state looks IDENTICAL to unselected — user can't tell which is picked ({kind})"
            )
        if not result:
            r.OK(f"[{path}] every radio-tab group visually differentiates its selected state ({kind})")

    def _scan_template_sources(self, r):
        """
        Static scan of every .html template on disk. No browser needed, so it
        covers pages the crawler never reaches (emails, admin, error pages).

        Catches:
          a) Multi-line {# ... #} — Django's short comment is SINGLE-LINE only.
             A multi-line one renders its body as literal text on the page.
          b) Unbalanced {% %} / {{ }} braces on a line.
        """
        import os
        from django.conf import settings as dj_settings

        roots = []
        for cfg in getattr(dj_settings, "TEMPLATES", []):
            roots.extend(str(d) for d in cfg.get("DIRS", []))
        # App template dirs too (core/templates, etc.)
        from django.apps import apps
        for app_cfg in apps.get_app_configs():
            cand = os.path.join(app_cfg.path, "templates")
            if os.path.isdir(cand):
                roots.append(cand)

        seen_files = set()
        bad_comments, bad_braces = [], []
        for root in roots:
            for dirpath, _dirnames, filenames in os.walk(root):
                if "site-packages" in dirpath or "venv" in dirpath:
                    continue
                for fn in filenames:
                    if not fn.endswith(".html"):
                        continue
                    path = os.path.join(dirpath, fn)
                    if path in seen_files:
                        continue
                    seen_files.add(path)
                    try:
                        with open(path, "r", encoding="utf-8", errors="replace") as fh:
                            lines = fh.read().split("\n")
                    except Exception:
                        continue
                    rel = os.path.relpath(path).replace("\\", "/")
                    for i, line in enumerate(lines, 1):
                        # (a) a line that OPENS {# but never closes it
                        opens = line.count("{#")
                        closes = line.count("#}")
                        if opens > closes:
                            bad_comments.append((rel, i, line.strip()[:90]))
                        # (b) unbalanced {% %} tag on one line. NOTE: we do NOT
                        # check {{ }} — CSS ("@keyframes x{0%{") and JSON-LD
                        # ('[{"@type"') legitimately unbalance those braces.
                        if line.count("{%") != line.count("%}"):
                            bad_braces.append((rel, i, "{% %}", line.strip()[:90]))

        for rel, ln, snippet in bad_comments:
            r.FAIL(
                f"[template-src] {rel}:{ln} multi-line {{# #}} comment — Django's "
                f"short comment is SINGLE-LINE; body renders as visible text. "
                f"Use {{% comment %}}. Line: {snippet!r}"
            )
        for rel, ln, kind_, snippet in bad_braces:
            r.WARN(f"[template-src] {rel}:{ln} unbalanced {kind_} on one line: {snippet!r}")
        if seen_files and not bad_comments:
            r.OK(f"[template-src] {len(seen_files)} templates scanned, no multi-line {{# #}} leaks")

    def _scan_mobile_hazards(self, page, base, r, kind, path, device):
        """
        Handheld-only failure modes. These do not reproduce on a resized
        desktop window, which is why they reach real customers.

          1. INPUT AUTO-ZOOM (iOS)  font-size < 16px on a focusable field makes
             Safari zoom the whole page in on focus. The user cannot zoom back
             out and the checkout form ends up half off-screen. Silent killer.
          2. 100vh (iOS)            vh includes the address bar, so a 100vh
             element overflows and pins content under the browser chrome.
             dvh/svh is the fix.
          3. SAFE-AREA (notched)    a fixed bottom element without
             env(safe-area-inset-bottom) padding sits under the home indicator.
          4. FIXED OVERLAP          fixed/sticky elements covering a tappable
             control (e.g. the WhatsApp FAB sitting on the checkout button).
          5. HOVER-ONLY REVEAL      content only reachable via :hover is
             unreachable on touch.
          6. TOUCH SCROLL TRAP      horizontally-overflowing box with
             overflow hidden, so a phone user cannot reach the rest.
        """
        if not device or not device.get("mobile"):
            return
        if not self._goto(page, base + path):
            return
        page.wait_for_timeout(500)
        notched = bool(device.get("notched"))
        try:
            out = page.evaluate("""(notched) => {
              const res = {zoom: [], vh: [], safe: [], overlap: [], hover: [], trap: []};
              const vw = document.documentElement.clientWidth;
              const vh = window.innerHeight;

              // 1. iOS input auto-zoom: any focusable field under 16px
              document.querySelectorAll('input, select, textarea').forEach(el => {
                const t = (el.type || '').toLowerCase();
                if (['hidden','submit','button','reset','checkbox','radio','image'].includes(t)) return;
                if (el.offsetParent === null) return;
                const fs = parseFloat(getComputedStyle(el).fontSize) || 16;
                if (fs < 16) {
                  res.zoom.push({
                    name: el.name || el.id || '(unnamed)',
                    type: t || el.tagName.toLowerCase(),
                    fs: Math.round(fs * 10) / 10,
                  });
                }
              });

              // 2. 100vh usage that actually overflows the visual viewport
              document.querySelectorAll('*').forEach(el => {
                const cs = getComputedStyle(el);
                const h = cs.height, mh = cs.minHeight;
                const b = el.getBoundingClientRect();
                if (b.width < 40 || b.height < 40) return;
                // element taller than the viewport AND sized in vh
                const styleAttr = (el.getAttribute('style') || '');
                const usesVh = /\\d+vh/.test(styleAttr);
                if (usesVh && b.height > vh + 2) {
                  res.vh.push({
                    tag: el.tagName.toLowerCase(),
                    cls: (el.className && String(el.className).split(' ')[0]) || '',
                    h: Math.round(b.height), vp: vh,
                  });
                }
              });

              // 3. Notch safe-area on fixed BOTTOM elements
              if (notched) {
                document.querySelectorAll('*').forEach(el => {
                  const cs = getComputedStyle(el);
                  if (cs.position !== 'fixed') return;
                  if (el.offsetParent === null && cs.position !== 'fixed') return;
                  const b = el.getBoundingClientRect();
                  if (b.height === 0 || b.width === 0) return;
                  // anchored to the bottom edge
                  if (b.bottom < vh - 24 || b.bottom > vh + 40) return;
                  const pb = cs.paddingBottom || '0px';
                  const bt = cs.bottom || '0px';
                  const guarded = /env\\(|constant\\(/.test(
                      (el.getAttribute('style') || '') + pb + bt);
                  if (!guarded && parseFloat(pb) < 12 && parseFloat(bt) < 12) {
                    res.safe.push({
                      tag: el.tagName.toLowerCase(),
                      cls: (el.className && String(el.className).split(' ')[0]) || el.id || '',
                      bottom: Math.round(b.bottom),
                    });
                  }
                });
              }

              // 4. Fixed/sticky element covering a tappable control
              const fixed = [...document.querySelectorAll('*')].filter(el => {
                const cs = getComputedStyle(el);
                if (cs.position !== 'fixed' && cs.position !== 'sticky') return false;
                if (cs.visibility === 'hidden' || cs.display === 'none') return false;
                if (parseFloat(cs.opacity || '1') < 0.05) return false;
                if (cs.pointerEvents === 'none') return false;
                const b = el.getBoundingClientRect();
                return b.width > 20 && b.height > 20 && b.top < vh && b.bottom > 0;
              });
              const tappable = [...document.querySelectorAll(
                  'a, button, input[type=submit], [role=button]')].filter(el => {
                if (el.offsetParent === null) return false;
                const b = el.getBoundingClientRect();
                return b.width > 20 && b.height > 20 && b.top >= 0 && b.bottom <= vh;
              });
              tappable.forEach(t => {
                const tb = t.getBoundingClientRect();
                const cx = tb.left + tb.width / 2, cy = tb.top + tb.height / 2;
                const hit = document.elementFromPoint(cx, cy);
                if (!hit) return;
                if (hit === t || t.contains(hit) || hit.contains(t)) return;
                // something else owns the centre of this control
                const blocker = fixed.find(f => f === hit || f.contains(hit));
                if (!blocker) return;
                res.overlap.push({
                  target: (t.textContent || '').trim().slice(0, 30) || t.tagName.toLowerCase(),
                  by: (blocker.className && String(blocker.className).split(' ')[0])
                      || blocker.id || blocker.tagName.toLowerCase(),
                });
              });

              // 6. Horizontal overflow the user cannot scroll to reach.
              //    A marquee/ticker/carousel overflows on purpose and animates
              //    its own content into view, so clipping it is correct.
              const isTicker = el => {
                for (let n = el; n; n = n.parentElement) {
                  const id = (n.id || '') + ' ' + (n.className ? String(n.className) : '');
                  if (/marquee|ticker|carousel|slider|scroller|swiper/i.test(id)) return true;
                  const anim = getComputedStyle(n).animationName;
                  if (anim && anim !== 'none') return true;
                }
                return false;
              };
              document.querySelectorAll('*').forEach(el => {
                const cs = getComputedStyle(el);
                if (el.scrollWidth <= el.clientWidth + 4) return;
                if (el.clientWidth < 60) return;
                const ox = cs.overflowX;
                if (ox === 'auto' || ox === 'scroll') return;      // reachable
                if (ox === 'visible') return;                      // spills, caught elsewhere
                if (isTicker(el)) return;                          // intentional
                res.trap.push({
                  tag: el.tagName.toLowerCase(),
                  cls: (el.className && String(el.className).split(' ')[0]) || '',
                  sw: el.scrollWidth, cw: el.clientWidth, ox,
                });
              });
              return res;
            }""", notched)
        except Exception:
            return

        for z in out["zoom"]:
            r.FAIL(f"[{path}] iOS AUTO-ZOOM: field '{z['name']}' ({z['type']}) has "
                   f"font-size {z['fs']}px (<16px). Safari zooms the page in on focus "
                   f"and the user can't zoom back out ({kind})")
        for v in out["vh"][:4]:
            r.WARN(f"[{path}] <{v['tag']}.{v['cls']}> is {v['h']}px tall in a {v['vp']}px "
                   f"viewport using vh units — iOS counts the address bar, use dvh/svh ({kind})")
        for s in out["safe"][:4]:
            r.WARN(f"[{path}] fixed bottom <{s['tag']}.{s['cls']}> has no "
                   f"env(safe-area-inset-bottom) padding — sits under the home "
                   f"indicator on notched devices ({kind})")
        for o in out["overlap"][:6]:
            r.FAIL(f"[{path}] TAP BLOCKED: '{o['target']}' is covered at its centre by "
                   f"'{o['by']}' — the tap hits the overlay, not the control ({kind})")
        for t in out["trap"][:4]:
            r.FAIL(f"[{path}] <{t['tag']}.{t['cls']}> overflows to {t['sw']}px inside "
                   f"{t['cw']}px with overflow-x:{t['ox']} — content unreachable by "
                   f"touch scroll ({kind})")
        if not any(out[k] for k in ("zoom", "overlap", "trap")):
            r.OK(f"[{path}] mobile hazards clear: no input auto-zoom, no blocked taps, "
                 f"no unreachable overflow ({kind})")

    def _scan_order_flow_mobile(self, page, base, r, kind, device):
        """
        The money path, driven with real taps on a real handheld profile:
        open the shop, tap Add to Cart, open the cart, confirm the checkout
        control is visible AND actually tappable (not covered by the WhatsApp
        FAB or a sticky bar). If this breaks, nobody can order.
        """
        if not device or not device.get("order_flow"):
            return
        if not self._goto(page, base + "/"):
            r.FAIL(f"[order-flow] home didn't load ({kind})")
            return
        page.wait_for_timeout(1200)
        page.evaluate("() => document.getElementById('products')?.scrollIntoView({block:'start'})")
        page.wait_for_timeout(500)

        btn = page.locator(".btn-add-cart:not([disabled])").first
        try:
            btn.tap(timeout=5000)          # real touch event, not a mouse click
        except Exception:
            try:
                btn.click(timeout=4000)
            except Exception as e:
                r.FAIL(f"[order-flow] couldn't tap Add to Cart: {str(e)[:70]} ({kind})")
                return
        page.wait_for_timeout(500)

        count = page.evaluate(
            "() => Number(document.getElementById('cart-count')?.textContent || 0)")
        if count < 1:
            r.FAIL(f"[order-flow] tapped Add to Cart but cart counter is {count} ({kind})")
            return

        bubble = page.locator("#cart-bubble")
        try:
            bubble.tap(timeout=4000)
        except Exception:
            try:
                bubble.click(timeout=3000)
            except Exception as e:
                r.FAIL(f"[order-flow] cart bubble not tappable: {str(e)[:70]} ({kind})")
                return
        page.wait_for_timeout(600)

        state = page.evaluate("""() => {
          const drawer = document.getElementById('cart-drawer');
          const btn = document.querySelector('.cart-checkout-btn');
          if (!drawer) return {no_drawer: true};
          const open = getComputedStyle(drawer).display !== 'none'
                    && getComputedStyle(drawer).visibility !== 'hidden';
          if (!btn) return {open, no_btn: true};
          const b = btn.getBoundingClientRect();
          const vh = window.innerHeight;
          const onScreen = b.top >= 0 && b.bottom <= vh + 1 && b.height > 0;
          const cx = b.left + b.width / 2, cy = b.top + b.height / 2;
          const hit = document.elementFromPoint(cx, cy);
          const reachable = !!hit && (hit === btn || btn.contains(hit) || hit.contains(btn));
          const blocker = reachable ? null :
            (hit ? ((hit.className && String(hit.className).split(' ')[0]) || hit.id
                    || hit.tagName.toLowerCase()) : 'nothing');
          return {open, onScreen, reachable, blocker,
                  top: Math.round(b.top), bottom: Math.round(b.bottom), vh};
        }""")

        if state.get("no_drawer"):
            r.FAIL(f"[order-flow] no #cart-drawer in the DOM ({kind})")
            return
        if not state.get("open"):
            r.FAIL(f"[order-flow] tapped the cart bubble but the drawer stayed closed ({kind})")
            return
        if state.get("no_btn"):
            r.FAIL(f"[order-flow] cart drawer open but no .cart-checkout-btn ({kind})")
            return
        if not state.get("onScreen"):
            r.FAIL(f"[order-flow] checkout button is OFF-SCREEN "
                   f"(top={state['top']} bottom={state['bottom']} viewport={state['vh']}) "
                   f"— customer can't reach it ({kind})")
        elif not state.get("reachable"):
            r.FAIL(f"[order-flow] checkout button is COVERED by '{state['blocker']}' — "
                   f"the tap won't reach it ({kind})")
        else:
            r.OK(f"[order-flow] add-to-cart -> cart opens -> checkout button visible and "
                 f"tappable ({kind})")

    def _scan_landscape(self, page, base, r, kind, device):
        """Phones get rotated. Landscape halves the height and is where fixed
        headers/footers most often eat the whole screen."""
        if not device or not device.get("mobile"):
            return
        vp = device["viewport"]
        page.set_viewport_size({"width": vp["height"], "height": vp["width"]})
        try:
            if not self._goto(page, base + "/"):
                return
            page.wait_for_timeout(700)
            res = page.evaluate("""() => {
              const vh = window.innerHeight;
              const de = document.documentElement;
              let chrome = 0;
              document.querySelectorAll('*').forEach(el => {
                const cs = getComputedStyle(el);
                if (cs.position !== 'fixed') return;
                if (cs.display === 'none' || cs.visibility === 'hidden') return;
                const b = el.getBoundingClientRect();
                if (b.width < de.clientWidth * 0.6) return;   // not a full-width bar
                if (b.height === 0 || b.height > vh) return;
                chrome += b.height;
              });
              return {
                hscroll: de.scrollWidth > de.clientWidth + 1,
                sw: de.scrollWidth, cw: de.clientWidth,
                chrome: Math.round(chrome), vh,
                pct: Math.round((chrome / vh) * 100),
              };
            }""")
            if res["hscroll"]:
                r.FAIL(f"[landscape] horizontal scroll at {vp['height']}x{vp['width']} "
                       f"({res['sw']}px > {res['cw']}px) ({kind})")
            elif res["pct"] >= 45:
                r.WARN(f"[landscape] fixed bars eat {res['pct']}% of the "
                       f"{res['vh']}px screen in landscape ({kind})")
            else:
                r.OK(f"[landscape] {vp['height']}x{vp['width']} no h-scroll, fixed chrome "
                     f"{res['pct']}% of screen ({kind})")
        finally:
            page.set_viewport_size(vp)

    def _scan_css_independence(self, ctx, base, r, kind):
        """
        Markup must not rely on CSS to hide half of itself.

        Real incident: the /info/ help tabs shipped two spans per tab
        (<span class="tab-long">Common Questions</span><span class="tab-short">
        Questions</span>) with CSS hiding one. Production served a stylesheet
        older than the template, nothing was hidden, and the tab rendered
        "Common QuestionsQuestions".

        This loads each page twice — once normally, once with every stylesheet
        aborted — and compares the text of every button/link. If a control's
        label changes when CSS is gone, its content depends on CSS and will
        render garbage the moment the stylesheet is stale, blocked, or 404s.
        """
        paths = ("/", "/info/", "/login/", "/register/", "/contact/", "/about/")

        def labels(block_css):
            page = ctx.new_page()
            if block_css:
                page.route("**/*.css", lambda route: route.abort())
            out = {}
            try:
                for p in paths:
                    if not self._goto(page, base + p):
                        continue
                    page.wait_for_timeout(350)
                    try:
                        out[p] = page.eval_on_selector_all(
                            "button, a",
                            "els => els.map(e => (e.textContent || '')"
                            ".split(/\\s+/).join(' ').trim()).filter(t => t.length > 0)")
                    except Exception:
                        pass
            finally:
                page.close()
            return out

        with_css = labels(False)
        no_css   = labels(True)

        offenders = []
        # (a) CSS-dependent content: the label grows when stylesheets are gone,
        #     i.e. CSS was hiding a sibling.
        for p in paths:
            a, b = with_css.get(p), no_css.get(p)
            if not a or not b:
                continue
            for styled, bare in zip(a, b):
                if styled == bare or styled.lower() == bare.lower():
                    continue
                if styled and styled in bare and len(bare) > len(styled):
                    offenders.append((p, "css-hidden-sibling", styled, bare))

        # (b) THE ACTUAL PRODUCTION FAILURE: both variants visible at once, so
        #     with-CSS and without-CSS look identical and (a) sees nothing. The
        #     signal is a control containing two visible child elements whose
        #     texts overlap ("Common Questions" + "Questions").
        page = ctx.new_page()
        try:
            for p in paths:
                if not self._goto(page, base + p):
                    continue
                page.wait_for_timeout(350)
                try:
                    dupes = page.evaluate("""() => {
                      const out = [];
                      document.querySelectorAll('button, a').forEach(ctrl => {
                        if (ctrl.offsetParent === null) return;
                        const kids = [...ctrl.children].filter(k => {
                          const cs = getComputedStyle(k);
                          if (cs.display === 'none' || cs.visibility === 'hidden') return false;
                          return (k.textContent || '').trim().length >= 3;
                        }).map(k => (k.textContent || '').split(/\\s+/).join(' ').trim());
                        for (let i = 0; i < kids.length; i++) {
                          for (let j = i + 1; j < kids.length; j++) {
                            const a = kids[i], b = kids[j];
                            const lo = a.length <= b.length ? a : b;
                            const hi = a.length <= b.length ? b : a;
                            if (hi.toLowerCase().includes(lo.toLowerCase())) {
                              out.push({ctrl: (ctrl.textContent||'').split(/\\s+/).join(' ').trim().slice(0,60),
                                        a, b});
                            }
                          }
                        }
                      });
                      return out;
                    }""")
                except Exception:
                    dupes = []
                for d in dupes:
                    offenders.append((p, "both-variants-visible", d["a"], d["b"]))
        finally:
            page.close()

        seen = set()
        for p, why, a, b in offenders:
            key = (p, a, b)
            if key in seen:
                continue
            seen.add(key)
            if why == "both-variants-visible":
                r.FAIL(
                    f"[css-independence] {p} one control shows BOTH {a!r} and {b!r} at "
                    f"once — overlapping sibling labels. If the stylesheet meant to hide "
                    f"one is stale or blocked, users read them concatenated. "
                    f"Use a single label ({kind})"
                )
            else:
                r.FAIL(
                    f"[css-independence] {p} control renders {a!r} with CSS but {b!r} "
                    f"without it — markup relies on CSS to hide a sibling. A stale or "
                    f"blocked stylesheet shows both. Use one label ({kind})"
                )
        if with_css and not seen:
            r.OK(f"[css-independence] no control depends on CSS to hide part of its "
                 f"own label ({kind})")

    def _scan_static_freshness(self, r):
        """
        Is the COLLECTED copy of every static file identical to its source?

        This is the local/production gap that caused the "Common Questions
        Questions" incident. Locally DEBUG=True serves css straight out of
        core/static/, so an edit is live instantly. Production runs
        DEBUG=False, which serves from staticfiles/ through a hashed manifest,
        so a source edit does NOTHING until `collectstatic --clear` rebuilds
        it. Templates deploy via git and update immediately; stylesheets do
        not. That skew is invisible locally by construction.

        Run this ON THE SERVER after deploying and it tells you straight away
        whether the stylesheet being served matches the code you shipped.
        """
        import os, json, hashlib
        from django.conf import settings as dj

        static_root = getattr(dj, "STATIC_ROOT", None)
        if not static_root or not os.path.isdir(static_root):
            r.WARN("[static-fresh] no STATIC_ROOT on disk — collectstatic has never "
                   "run here. Normal on a dev box; on the server it means the site "
                   "is serving nothing or stale assets.")
            return

        # Map source-relative path -> collected (possibly hashed) filename.
        manifest = {}
        mpath = os.path.join(static_root, "staticfiles.json")
        if os.path.isfile(mpath):
            try:
                with open(mpath, "r", encoding="utf-8") as fh:
                    manifest = (json.load(fh) or {}).get("paths", {}) or {}
            except Exception:
                manifest = {}

        def digest(path):
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            return h.hexdigest()

        src_root = os.path.join(os.getcwd(), "core", "static")
        if not os.path.isdir(src_root):
            return
        stale, missing, checked = [], [], 0
        for dirpath, _dn, filenames in os.walk(src_root):
            for fn in filenames:
                if not fn.endswith((".css", ".js")):
                    continue
                src = os.path.join(dirpath, fn)
                rel = os.path.relpath(src, src_root).replace("\\", "/")
                # Prefer the manifest's hashed name; fall back to the plain path.
                collected_rel = manifest.get(rel, rel)
                dst = os.path.join(static_root, collected_rel.replace("/", os.sep))
                if not os.path.isfile(dst):
                    missing.append(rel)
                    continue
                checked += 1
                try:
                    if digest(src) != digest(dst):
                        stale.append(rel)
                except Exception:
                    pass

        for rel in missing[:8]:
            r.FAIL(f"[static-fresh] {rel} has NO collected copy in STATIC_ROOT — "
                   f"run: manage.py collectstatic --noinput --clear")
        for rel in stale[:8]:
            r.FAIL(f"[static-fresh] {rel} differs from its collected copy — the served "
                   f"stylesheet/script is OLDER than the source. This is exactly how "
                   f"templates and CSS drift apart in production. "
                   f"Run: manage.py collectstatic --noinput --clear")
        if checked and not stale and not missing:
            r.OK(f"[static-fresh] all {checked} collected css/js files match their "
                 f"source (no template/stylesheet skew)")

    def _scan_autofocus(self, r):
        """
        A bare `autofocus` attribute pops the on-screen keyboard the moment a
        phone loads the page, covering most of the form before the customer
        has read it. Use data-autofocus + the pointer-gated focus in base.html.
        """
        import re
        # Must look like a real HTML attribute: whitespace before, and end of
        # attribute after (space, /, >, or =). The word appearing in a JS or
        # HTML comment must not count — that false-positived on this very
        # scanner's own explanatory comment in base.html.
        attr = re.compile(r"\sautofocus(?=[\s/>=]|$)")
        hits = []
        for path, lines in self._iter_templates(self._template_roots()):
            for i, line in enumerate(lines, 1):
                stripped = line.strip()
                if stripped.startswith(("//", "*", "<!--", "#", "{#")):
                    continue
                if "data-autofocus" in line:
                    continue
                # only consider the part of the line that is inside a tag
                in_tag = re.sub(r"//.*$", "", line)
                if attr.search(in_tag):
                    hits.append((path, i, stripped[:80]))
        for path, ln, snip in hits:
            r.FAIL(f"[autofocus] {path}:{ln} bare `autofocus` opens the phone keyboard "
                   f"on page load and hides the form. Use data-autofocus (base.html "
                   f"focuses it on pointer devices only). Line: {snip!r}")
        if not hits:
            r.OK("[autofocus] no bare autofocus attributes (phone keyboard won't "
                 "open until the user taps a field)")

    def _scan_orphaned_admin_content(self, page, base, r, kind):
        """
        An admin field the owner has filled in, that never reaches the page.

        Real incident: DeliveryInfo.same_day_note was set to "Order before
        5:00 PM" in admin, but the template had a hardcoded "Order by 2:00 PM"
        — so customers were shown the wrong cut-off time and editing admin did
        nothing. The field existed, the admin form worked, the value saved.
        It just was not rendered.

        For each singleton content model, compare every text value the owner
        has actually set against the HTML of the page that model drives.
        A value that is set but absent from the page is either dead config or
        a hardcoded string overriding it.
        """
        import re
        from django.utils.html import escape

        try:
            from core import models as M
        except Exception:
            return

        # model -> page it drives
        mapping = [
            ("DeliveryInfo", "/info/"),
            ("ContactPage",  "/contact/"),
            ("AboutPage",    "/about/"),
            ("VacancyPage",  "/vacancy/"),
        ]
        SKIP = {"map_embed", "meta_keywords"}     # raw HTML / not rendered verbatim

        for model_name, path in mapping:
            model = getattr(M, model_name, None)
            if model is None or not hasattr(model, "load"):
                continue
            try:
                obj = model.load()
            except Exception:
                continue
            if not self._goto(page, base + path):
                continue
            page.wait_for_timeout(400)
            try:
                html = page.content()
            except Exception:
                continue

            missing = []
            for f in model._meta.get_fields():
                if not hasattr(f, "attname") or f.name in SKIP:
                    continue
                if f.get_internal_type() not in ("CharField", "TextField"):
                    continue
                val = (getattr(obj, f.name, "") or "").strip()
                # Only meaningful, distinctive values — short ones give false hits.
                if len(val) < 8:
                    continue
                # First line / first clause is enough to prove it rendered.
                probe = val.split("\n")[0].strip()[:60]
                if len(probe) < 8:
                    continue
                if probe in html or escape(probe) in html:
                    continue
                # Whitespace in the DB may be collapsed differently in HTML.
                loose = re.sub(r"\s+", r"\\s+", re.escape(probe))
                if re.search(loose, html):
                    continue
                missing.append((f.name, probe))

            for fname, probe in missing[:6]:
                r.FAIL(
                    f"[orphan-admin-content] {model_name}.{fname} is set to {probe!r} "
                    f"but that text does NOT appear on {path}. Either the template "
                    f"hardcodes something else over it, or the field is dead config. "
                    f"Editing it in admin changes nothing ({kind})"
                )
            if not missing:
                r.OK(f"[orphan-admin-content] every value set on {model_name} actually "
                     f"renders on {path} ({kind})")

    def _scan_site_url_config(self, r):
        """
        settings.SITE_URL is used to build absolute links that leave the app —
        the "View in admin" link in every order-notification email, canonical
        tags, OG URLs. If it does not match a host the site actually answers
        on, every one of those links is broken and nobody notices, because the
        pages themselves work fine.

        Real case: order emails linked to https://falfruit.com/godpanel/... on
        a site served from falfruitnepal.com, because .env never set SITE_URL
        and the default was wrong.
        """
        from django.conf import settings as dj
        from urllib.parse import urlparse

        site_url = (getattr(dj, "SITE_URL", "") or "").strip()
        hosts = [h.strip().lower() for h in getattr(dj, "ALLOWED_HOSTS", []) if h.strip()]
        if not site_url:
            r.FAIL("[site-url] SITE_URL is empty — absolute links in emails and "
                   "canonical tags will be malformed")
            return
        host = (urlparse(site_url).hostname or "").lower()
        if not host:
            r.FAIL(f"[site-url] SITE_URL={site_url!r} has no hostname")
            return
        if not hosts or "*" in hosts:
            r.WARN(f"[site-url] SITE_URL host is {host!r}; ALLOWED_HOSTS is empty or "
                   f"'*' so it can't be cross-checked")
            return

        def matches(h, allowed):
            if allowed.startswith("."):
                return h == allowed[1:] or h.endswith(allowed)
            return h == allowed

        if any(matches(host, a) for a in hosts):
            r.OK(f"[site-url] SITE_URL host {host!r} is in ALLOWED_HOSTS — links "
                 f"in order emails and canonical tags point at the real site")
        else:
            r.FAIL(
                f"[site-url] SITE_URL is {site_url!r} but this site answers on "
                f"{hosts}. Every absolute link built from it — the 'View in admin' "
                f"link in ORDER EMAILS, canonical tags, OG urls — points at the "
                f"wrong domain. Set SITE_URL in .env to the real https:// origin."
            )

    def _scan_dead_models(self, r):
        """
        A model registered in admin but referenced NOWHERE in views/urls/
        templates is dead weight — it shows up in the admin sidebar, confuses
        staff, and its table accrues rows nobody reads.

        Bit us twice: WishlistItem (no heart button anywhere) and
        PasswordResetRequest (replaced by the OTP flow but left in admin).
        """
        import os, re
        from django.apps import apps
        from django.contrib import admin as dj_admin

        def strip_noise(text, is_py):
            """Remove comments + docstrings so a model NAMED in prose doesn't
            count as a usage. Without this the scanner matched its OWN
            docstring naming example models and reported them as alive."""
            if is_py:
                text = re.sub(r'"""[\s\S]*?"""', " ", text)
                text = re.sub(r"'''[\s\S]*?'''", " ", text)
                text = re.sub(r"(?m)#.*$", " ", text)
            else:
                text = re.sub(r"<!--[\s\S]*?-->", " ", text)
                text = re.sub(r"\{#[\s\S]*?#\}", " ", text)
                text = re.sub(r"\{%\s*comment\s*%\}[\s\S]*?\{%\s*endcomment\s*%\}",
                              " ", text)
            return text

        # Collect every source file that could legitimately USE a model.
        haystack = []
        proj = os.getcwd()
        self_path = os.path.abspath(__file__)
        for sub in ("core",):
            for dirpath, dirnames, filenames in os.walk(os.path.join(proj, sub)):
                dirnames[:] = [d for d in dirnames
                               if d not in ("migrations", "__pycache__", "static")]
                for fn in filenames:
                    if not fn.endswith((".py", ".html")):
                        continue
                    # admin.py registers everything; it can't prove liveness.
                    if fn == "admin.py":
                        continue
                    p = os.path.join(dirpath, fn)
                    # This scanner's own source names models in its docstrings.
                    if os.path.abspath(p) == self_path:
                        continue
                    try:
                        with open(p, "r", encoding="utf-8", errors="replace") as fh:
                            raw = fh.read()
                        haystack.append((os.path.relpath(p).replace("\\", "/"),
                                         strip_noise(raw, fn.endswith(".py"))))
                    except Exception:
                        pass

        # Every model registered on ANY admin site.
        registered = set()
        for site in {dj_admin.site, *self._extra_admin_sites()}:
            registered.update(site._registry.keys())

        dead = []
        for model in registered:
            if model._meta.app_label != "core":
                continue
            name = model.__name__
            pat = re.compile(r"\b" + re.escape(name) + r"\b")
            related = re.compile(
                r"\b(" + re.escape(model._meta.model_name) + r"s?|"
                + re.escape(model._meta.model_name) + r"_set)\b", re.I)
            hits = []
            for path, text in haystack:
                # tests.py mentioning it in a docstring isn't real usage
                if path.endswith("tests.py"):
                    continue
                if pat.search(text) or related.search(text):
                    hits.append(path)
            if not hits:
                try:
                    rows = model.objects.count()
                except Exception:
                    rows = "?"
                dead.append((name, rows))

        for name, rows in dead:
            r.WARN(
                f"[dead-model] {name} is registered in admin but referenced in NO "
                f"view/url/template ({rows} rows). Either wire it up or delete the "
                f"model + admin + add a DeleteModel migration."
            )
        if registered and not dead:
            r.OK(f"[dead-model] all {len([m for m in registered if m._meta.app_label == 'core'])} "
                 f"core models registered in admin are actually used")

    def _scan_admin_visibility(self, r):
        """
        A model can be registered in admin, listed in the sidebar groups, and
        STILL be invisible to the people who run the shop — because staff
        accounts lack its permission. Superusers see everything, so this is
        invisible to whoever developed it.

        Real case: SMS Settings / Otp / Error Logs were added after the
        permission-granting migration, so the owner literally could not find
        the screen to paste their SMS API token.

        Also flags drift between the admin sidebar _GROUPS config and what is
        actually registered.
        """
        from django.contrib.auth.models import User
        from django.test import RequestFactory

        sites = self._extra_admin_sites()
        if not sites:
            return
        site = next(iter(sites))

        registered = {m.__name__ for m in site._registry}

        # _GROUPS drift (names that point at nothing / models in no group)
        try:
            from core.admin import _GROUPS
            listed = {n for _, names in _GROUPS for n in names}
            for ghost in sorted(listed - registered):
                r.WARN(f"[admin-groups] '{ghost}' is in the sidebar _GROUPS config but "
                       f"is not registered in admin — dead entry, never renders")
            for orphan in sorted(registered - listed):
                r.WARN(f"[admin-groups] '{orphan}' is registered in admin but is in NO "
                       f"_GROUPS section — it will not appear in the sidebar at all")
        except Exception:
            pass

        rf = RequestFactory()
        staff = list(User.objects.filter(is_staff=True, is_superuser=False, is_active=True))
        if not staff:
            r.WARN("[admin-visibility] no non-superuser staff account exists to test "
                   "sidebar visibility against")
            return
        for user in staff:
            req = rf.get("/godpanel/")
            req.user = user
            try:
                visible = {m["object_name"]
                           for grp in site.get_app_list(req) for m in grp["models"]}
            except Exception as e:
                r.WARN(f"[admin-visibility] couldn't build app list for {user.username!r}: "
                       f"{str(e)[:80]}")
                continue
            # Only core models matter — auth.Group being hidden is intentional.
            core_registered = {m.__name__ for m in site._registry
                               if m._meta.app_label == "core"}
            hidden = sorted(core_registered - visible)
            for name in hidden:
                r.FAIL(
                    f"[admin-visibility] staff user {user.username!r} CANNOT SEE '{name}' "
                    f"in the admin — missing model permission. Superusers see it, so this "
                    f"hides silently. Run migrate (post_migrate grants core perms) or "
                    f"add the permission by hand."
                )
            if not hidden:
                r.OK(f"[admin-visibility] staff user {user.username!r} can reach all "
                     f"{len(core_registered)} core admin screens")

    def _extra_admin_sites(self):
        """Find custom AdminSite instances (we use FalfruitAdminSite)."""
        from django.contrib.admin.sites import AdminSite
        sites = set()
        try:
            import core.admin as ca
            for val in vars(ca).values():
                if isinstance(val, AdminSite):
                    sites.add(val)
        except Exception:
            pass
        return sites

    def _scan_static_refs(self, r):
        """
        Every {% static 'x' %} path must exist on disk, and every ?v= cache-bust
        must be present. A typo'd static path 404s silently — the page still
        renders, just unstyled or without that image.
        """
        import os, re
        from django.contrib.staticfiles import finders

        roots = self._template_roots()
        pat = re.compile(r"""\{%\s*static\s+['"]([^'"]+)['"]""")
        missing, seen = [], set()
        for path, lines in self._iter_templates(roots):
            for i, line in enumerate(lines, 1):
                for m in pat.finditer(line):
                    ref = m.group(1)
                    if ref in seen:
                        continue
                    seen.add(ref)
                    if finders.find(ref) is None:
                        missing.append((path, i, ref))
        for path, ln, ref in missing:
            r.FAIL(f"[static-ref] {path}:{ln} {{% static '{ref}' %}} — file NOT FOUND "
                   f"in any static dir; will 404 at runtime")
        if seen and not missing:
            r.OK(f"[static-ref] {len(seen)} unique {{% static %}} paths all resolve on disk")

    def _scan_url_and_include_refs(self, r):
        """
        {% url 'name' %} must resolve, {% include %} / {% extends %} targets must
        exist. Both raise at RENDER time, i.e. a 500 on a page you didn't test.
        """
        import re
        from django.urls import reverse, NoReverseMatch
        from django.template.loader import get_template
        from django.template import TemplateDoesNotExist

        roots = self._template_roots()
        url_pat = re.compile(r"""\{%\s*url\s+['"]([^'"]+)['"]""")
        inc_pat = re.compile(r"""\{%\s*(?:include|extends)\s+['"]([^'"]+)['"]""")
        bad_urls, bad_incs, seen_u, seen_i = [], [], set(), set()
        for path, lines in self._iter_templates(roots):
            for i, line in enumerate(lines, 1):
                for m in url_pat.finditer(line):
                    nm = m.group(1)
                    if nm in seen_u:
                        continue
                    seen_u.add(nm)
                    try:
                        reverse(nm)
                    except NoReverseMatch as e:
                        # args/kwargs variants legitimately fail a bare reverse();
                        # only flag when the NAME itself is unknown.
                        if "not a valid view function or pattern name" in str(e):
                            bad_urls.append((path, i, nm))
                    except Exception:
                        pass
                for m in inc_pat.finditer(line):
                    tp = m.group(1)
                    if tp in seen_i or "{{" in tp:
                        continue
                    seen_i.add(tp)
                    try:
                        get_template(tp)
                    except TemplateDoesNotExist:
                        bad_incs.append((path, i, tp))
                    except Exception:
                        pass
        for path, ln, nm in bad_urls:
            r.FAIL(f"[url-ref] {path}:{ln} {{% url '{nm}' %}} — no such URL name; "
                   f"raises NoReverseMatch (500) when this page renders")
        for path, ln, tp in bad_incs:
            r.FAIL(f"[tpl-ref] {path}:{ln} include/extends '{tp}' — template does not exist; "
                   f"raises TemplateDoesNotExist (500)")
        if (seen_u or seen_i) and not bad_urls and not bad_incs:
            r.OK(f"[url-ref] {len(seen_u)} url names + {len(seen_i)} include/extends targets all resolve")

    def _scan_orphan_onclick(self, r):
        """
        onclick="doThing()" where doThing is defined nowhere = a dead button.
        Silent: clicking it throws ReferenceError in the console and the user
        sees nothing happen. Exactly the class that bit us when a JS helper was
        deleted but its markup stayed.
        """
        import os, re
        roots = self._template_roots()

        # Gather every JS function name we define anywhere.
        defined = set()
        js_sources = []
        for dirpath, _dn, filenames in os.walk(os.path.join(os.getcwd(), "core", "static")):
            for fn in filenames:
                if fn.endswith(".js"):
                    try:
                        with open(os.path.join(dirpath, fn), "r", encoding="utf-8", errors="replace") as fh:
                            js_sources.append(fh.read())
                    except Exception:
                        pass
        for path, lines in self._iter_templates(roots):
            js_sources.append("\n".join(lines))     # inline <script> blocks count
        for src in js_sources:
            defined.update(re.findall(r"function\s+([A-Za-z_$][\w$]*)\s*\(", src))
            defined.update(re.findall(r"(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function|\()", src))
            defined.update(re.findall(r"window\.([A-Za-z_$][\w$]*)\s*=", src))

        BUILTIN = {"alert", "confirm", "print", "open", "close", "history",
                   "location", "reload", "submit", "focus", "blur", "scrollTo",
                   "setTimeout", "fetch", "event", "this", "return",
                   # JS keywords that are followed by '(' but aren't calls
                   "if", "for", "while", "switch", "catch", "typeof",
                   "function", "new", "delete", "void", "in", "do"}
        # \bon... so 'textContent =' / 'buttonClicked =' don't match as handlers
        call_pat = re.compile(r"""\bon[a-z]+\s*=\s*["']([^"']+)["']""")
        fn_pat   = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\(")
        orphans = []
        for path, lines in self._iter_templates(roots):
            for i, line in enumerate(lines, 1):
                for m in call_pat.finditer(line):
                    body = m.group(1)
                    for fm in fn_pat.finditer(body):
                        name = fm.group(1)
                        if name in BUILTIN or name in defined:
                            continue
                        # skip member calls  this.x()  /  el.focus()
                        idx = fm.start()
                        if idx > 0 and body[idx - 1] == ".":
                            continue
                        orphans.append((path, i, name, body[:60]))
        seen = set()
        for path, ln, name, body in orphans:
            key = (path, name)
            if key in seen:
                continue
            seen.add(key)
            r.FAIL(f"[dead-handler] {path}:{ln} on*=\"{body}\" calls {name}() which is "
                   f"defined NOWHERE — clicking throws ReferenceError, button does nothing")
        if not orphans:
            r.OK("[dead-handler] every inline on*= handler calls a function that exists")

    def _scan_css_media_overrides(self, r):
        """
        The footer bug: .footer-grid got a 2-column layout inside
        @media(max-width:480px), then a LATER @media(max-width:640px) block
        reset it to 1fr. Both match a 400px phone; source order wins, so the
        earlier, more specific rule silently lost.

        Flag any selector+property defined in two media blocks where the LATER
        block has a WIDER max-width (so it also matches the narrower range).
        """
        import os, re
        css_dir = os.path.join(os.getcwd(), "core", "static", "css")
        if not os.path.isdir(css_dir):
            return
        conflicts = []
        for fn in sorted(os.listdir(css_dir)):
            if not fn.endswith(".css"):
                continue
            path = os.path.join(css_dir, fn)
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except Exception:
                continue
            # decls[(selector, prop)] = [(max_width, line, order), ...]
            decls = {}
            order = 0
            for mq in re.finditer(
                    r"@media[^{]*?max-width:\s*(\d+)px[^{]*\{", text):
                mw = int(mq.group(1))
                # crude brace matching for this media block
                start = mq.end()
                depth, j = 1, start
                while j < len(text) and depth:
                    if text[j] == "{":
                        depth += 1
                    elif text[j] == "}":
                        depth -= 1
                    j += 1
                block = text[start:j - 1]
                line_of_block = text[:mq.start()].count("\n") + 1
                for rule in re.finditer(r"([^{}]+)\{([^{}]*)\}", block):
                    sels = [s.strip() for s in rule.group(1).split(",") if s.strip()]
                    pairs = []
                    for p in rule.group(2).split(";"):
                        if ":" not in p:
                            continue
                        k, _, v = p.partition(":")
                        pairs.append((k.strip().lower(), " ".join(v.split())))
                    ln = line_of_block + block[:rule.start()].count("\n")
                    for sel in sels:
                        if sel.startswith("@") or not sel:
                            continue
                        for prop, val in pairs:
                            order += 1
                            decls.setdefault((sel, prop), []).append((mw, ln, order, val))
            # A BASE (no media query) rule that appears AFTER a media-query
            # rule for the same selector+property wins at every width, so the
            # responsive override silently never applies. Same specificity ->
            # source order decides.
            last_mq_line = {}
            for (sel, prop), entries in decls.items():
                last_mq_line[(sel, prop)] = max(e[1] for e in entries)
            for m in re.finditer(r"(?m)^([^@{}/\s][^{}]*)\{([^{}]*)\}", text):
                sels = [s.strip() for s in m.group(1).split(",") if s.strip()]
                ln = text[:m.start()].count("\n") + 1
                for p in m.group(2).split(";"):
                    if ":" not in p:
                        continue
                    k, _, v = p.partition(":")
                    key = (None, k.strip().lower())
                    for sel in sels:
                        mq_ln = last_mq_line.get((sel, k.strip().lower()))
                        if mq_ln and ln > mq_ln:
                            r.FAIL(
                                f"[css-order] {fn}: base rule '{sel} {{{k.strip()}}}' at "
                                f"line {ln} comes AFTER a @media rule for the same "
                                f"property at line {mq_ln}. Same specificity, so the base "
                                f"rule wins at EVERY width and the responsive override "
                                f"never applies. Move it above the media query."
                            )

            for (sel, prop), entries in decls.items():
                if len(entries) < 2:
                    continue
                entries.sort(key=lambda e: e[2])       # source order
                for a, b in zip(entries, entries[1:]):
                    mw_a, ln_a, _, val_a = a
                    mw_b, ln_b, _, val_b = b
                    # b comes LATER and covers a WIDER range -> it wins inside a's range
                    if mw_b > mw_a:
                        conflicts.append(
                            (fn, sel, prop, mw_a, ln_a, val_a, mw_b, ln_b, val_b))
        for fn, sel, prop, mw_a, ln_a, val_a, mw_b, ln_b, val_b in conflicts:
            if val_a == val_b:
                r.WARN(
                    f"[css-override] {fn}: '{sel} {{{prop}: {val_a}}}' declared twice — "
                    f"line {ln_a} @media(max-width:{mw_a}px) is dead code, line {ln_b} "
                    f"@media(max-width:{mw_b}px) already covers it with the same value."
                )
            else:
                r.FAIL(
                    f"[css-override] {fn}: '{sel} {{{prop}: {val_a}}}' at line {ln_a} in "
                    f"@media(max-width:{mw_a}px) NEVER APPLIES — line {ln_b} in the LATER, "
                    f"WIDER @media(max-width:{mw_b}px) overrides it with '{val_b}'."
                )
        if not conflicts:
            r.OK("[css-override] no media-query rule is shadowed by a later, wider one")

    def _scan_missing_migrations(self, r):
        """makemigrations --check: a model change with no migration breaks deploy."""
        from io import StringIO
        from django.core.management import call_command
        buf = StringIO()
        try:
            call_command("makemigrations", "--check", "--dry-run",
                         stdout=buf, stderr=buf, verbosity=1)
            r.OK("[migrations] no un-migrated model changes")
        except SystemExit:
            r.FAIL(f"[migrations] model changes with NO migration — deploy will drift: "
                   f"{buf.getvalue().strip()[:300]}")
        except Exception as e:
            r.WARN(f"[migrations] check couldn't run: {str(e)[:120]}")

    # ── shared helpers for the static scanners ──────────────────────────────
    def _template_roots(self):
        import os
        from django.conf import settings as dj
        from django.apps import apps
        roots = [str(d) for cfg in getattr(dj, "TEMPLATES", []) for d in cfg.get("DIRS", [])]
        for app in apps.get_app_configs():
            cand = os.path.join(app.path, "templates")
            if os.path.isdir(cand) and "site-packages" not in cand:
                roots.append(cand)
        return roots

    def _iter_templates(self, roots):
        import os
        if getattr(self, "_tpl_cache", None) is not None:
            yield from self._tpl_cache
            return
        cache, seen = [], set()
        for root in roots:
            for dirpath, _dn, filenames in os.walk(root):
                if "site-packages" in dirpath or "venv" in dirpath:
                    continue
                for fn in filenames:
                    if not fn.endswith(".html"):
                        continue
                    p = os.path.join(dirpath, fn)
                    if p in seen:
                        continue
                    seen.add(p)
                    try:
                        with open(p, "r", encoding="utf-8", errors="replace") as fh:
                            cache.append((os.path.relpath(p).replace("\\", "/"),
                                          fh.read().split("\n")))
                    except Exception:
                        pass
        self._tpl_cache = cache
        yield from cache

    def _scan_csrf_failure_wired(self, page, base, r, kind):
        """
        Sanity-check that CSRF_FAILURE_VIEW resolves to a real friendly page,
        not the default "Forbidden (CSRF cookie not set)" Django dump. Does a
        POST to /login/ with no cookies/token and inspects the response.
        """
        try:
            resp = page.request.post(
                base + "/login/",
                data={"phone": "0", "password": "x"},
                headers={"Referer": base + "/login/"},
            )
        except Exception as e:
            r.WARN(f"[csrf] couldn't POST to /login/ without token: {e} ({kind})")
            return
        if resp.status != 403:
            r.FAIL(f"[csrf] tokenless POST /login/ returned {resp.status}, expected 403 ({kind})")
            return
        body = resp.text() or ""
        # Look for the friendly page's key markers, not Django's default.
        if "csrfReloadBtn" not in body or "session refreshed" not in body.lower():
            r.FAIL(f"[csrf] 403 body is NOT the friendly csrf_failure.html — CSRF_FAILURE_VIEW not wired ({kind})")
        else:
            r.OK(f"[csrf] tokenless POST → friendly session-expired page with reload button ({kind})")

    def _audit_page_health(self, page, r, kind, name):
        """
        One fast JS pass that catches TEN bug classes on any page:
          1. Broken <img> (naturalWidth === 0)
          2. Broken <video>/<source> (networkState=3 or error)
          3. Duplicate id="…" in the DOM
          4. Interactive elements with NO accessible name (icon-only buttons)
          5. Dead <a> — href="#" / javascript:void(0) with no click handler
          6. POST forms missing csrfmiddlewaretoken
          7. Meta essentials missing (description, viewport)
          8. <button> inside <form> without an explicit type attribute
             (defaults to submit — silent form-submit trap)
          9. Non-hidden form controls with no associated label/aria
         10. Mobile: touch targets < 32px (hard to tap)
        """
        try:
            page.wait_for_load_state("domcontentloaded", timeout=3000)
        except Exception:
            pass
        try:
            audit = page.evaluate("""(isMobile) => {
              const out = {
                broken_imgs: [], broken_media: [], dup_ids: [], no_a11y: [],
                dead_links: [], forms_no_csrf: [], meta_missing: [],
                btn_no_type: [], inputs_no_label: [], tiny_touch: [],
                raw_template: [],
              };
              // 0. RAW TEMPLATE SYNTAX leaking into rendered output.
              //    Django's {# #} comment is SINGLE-LINE ONLY — a multi-line
              //    one renders as literal text on the page. Same for an
              //    unclosed {% %} or {{ }}. Catch every variant.
              (function () {
                const walker = document.createTreeWalker(
                  document.body, NodeFilter.SHOW_TEXT, null
                );
                const marks = ['{#', '#}', '{%', '%}', '{{', '}}'];
                const hasMark = s => marks.some(m => s.indexOf(m) !== -1);
                let n;
                while ((n = walker.nextNode())) {
                  const p = n.parentElement;
                  if (!p) continue;
                  const tag = p.tagName;
                  if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT') continue;
                  const txt = (n.nodeValue || '').trim();
                  if (!txt || !hasMark(txt)) continue;
                  out.raw_template.push({
                    text: txt.split(/\\s+/).join(' ').slice(0, 120),
                    parent: tag.toLowerCase(),
                    cls: (p.className && String(p.className).split(' ')[0]) || '',
                  });
                }
              })();
              // 1. Broken images
              document.querySelectorAll('img').forEach(img => {
                if (img.getAttribute('loading') === 'lazy' && !img.complete) return;
                if (img.offsetParent === null) return;             // hidden
                if (img.complete && img.naturalWidth === 0) {
                  out.broken_imgs.push({
                    src: (img.currentSrc || img.src || '').slice(0, 140),
                    alt: (img.alt || '').slice(0, 40),
                  });
                }
              });
              // 2. Broken <video>/<source>
              document.querySelectorAll('video').forEach(v => {
                if (v.error) out.broken_media.push({src: (v.currentSrc || '').slice(0, 140), code: v.error.code});
                else if (v.networkState === 3) out.broken_media.push({src: (v.currentSrc || '').slice(0, 140), code: 'NO_SOURCE'});
              });
              // 3. Duplicate IDs
              const idMap = {};
              document.querySelectorAll('[id]').forEach(el => {
                (idMap[el.id] ||= []).push(el.tagName.toLowerCase());
              });
              Object.entries(idMap).forEach(([id, tags]) => {
                if (tags.length > 1) out.dup_ids.push({id, count: tags.length, tags: tags.slice(0, 3)});
              });
              // 4. Accessible name check
              function accName(el) {
                const text = (el.textContent || '').trim();
                if (text) return text;
                const aria = el.getAttribute('aria-label') || el.getAttribute('title');
                if (aria && aria.trim()) return aria.trim();
                const img = el.querySelector('img[alt]');
                if (img && img.getAttribute('alt') && img.getAttribute('alt').trim()) return img.getAttribute('alt').trim();
                return '';
              }
              document.querySelectorAll('button, a').forEach(el => {
                if (el.offsetParent === null) return;
                const b = el.getBoundingClientRect();
                if (b.width < 4 || b.height < 4) return;
                if (accName(el)) return;
                out.no_a11y.push({
                  tag: el.tagName.toLowerCase(),
                  cls: (el.className && String(el.className).split(' ')[0]) || '',
                  html: el.outerHTML.slice(0, 90).replace(/\\s+/g, ' '),
                });
              });
              // 5. Dead anchors
              document.querySelectorAll('a[href]').forEach(a => {
                if (a.offsetParent === null) return;
                const h = a.getAttribute('href') || '';
                const isDead = h === '#' || h === '' || h.startsWith('javascript:void');
                if (!isDead) return;
                if (a.hasAttribute('onclick')) return;
                if (a.dataset && (a.dataset.toggle || a.dataset.action || a.dataset.nav)) return;
                out.dead_links.push({
                  href: h,
                  text: (a.textContent || '').trim().slice(0, 40),
                });
              });
              // 6. CSRF token in POST forms
              document.querySelectorAll('form').forEach(f => {
                const method = (f.getAttribute('method') || 'get').toLowerCase();
                if (method !== 'post') return;
                if (f.querySelector('input[name=csrfmiddlewaretoken]')) return;
                out.forms_no_csrf.push({
                  action: f.getAttribute('action') || '(current)',
                  id: f.id || '',
                });
              });
              // 7. Meta essentials
              if (!document.querySelector('meta[name=viewport]')) out.meta_missing.push('viewport');
              const desc = document.querySelector('meta[name=description]');
              if (!desc || !(desc.getAttribute('content') || '').trim()) out.meta_missing.push('description');
              // 8. Button without type attribute inside form (defaults to submit)
              document.querySelectorAll('form button').forEach(b => {
                if (b.hasAttribute('type')) return;
                if (b.offsetParent === null) return;
                out.btn_no_type.push({
                  text: (b.textContent || '').trim().slice(0, 40),
                  form: (b.closest('form').getAttribute('action') || '(current)'),
                });
              });
              // 9. Form controls without associated label
              document.querySelectorAll('form input, form select, form textarea').forEach(el => {
                const type = (el.type || '').toLowerCase();
                if (['hidden', 'submit', 'button', 'reset', 'image'].includes(type)) return;
                if (el.offsetParent === null) return;
                if (el.getAttribute('aria-label')) return;
                if (el.getAttribute('aria-labelledby')) return;
                if (el.closest('label')) return;
                if (el.id && document.querySelector(`label[for="${el.id}"]`)) return;
                out.inputs_no_label.push({
                  tag: el.tagName.toLowerCase(),
                  type: type || '(none)',
                  name: el.name || '(unnamed)',
                });
              });
              // 10. Touch targets on mobile
              if (isMobile) {
                document.querySelectorAll('a, button, input[type=submit], input[type=button], [role=button]').forEach(el => {
                  if (el.offsetParent === null) return;
                  const b = el.getBoundingClientRect();
                  if (b.width === 0 || b.height === 0) return;
                  if (b.height < 32 || b.width < 32) {
                    out.tiny_touch.push({
                      tag: el.tagName.toLowerCase(),
                      text: (el.textContent || el.value || '').trim().slice(0, 30),
                      w: Math.round(b.width),
                      h: Math.round(b.height),
                    });
                  }
                });
              }
              return out;
            }""", kind != "desktop")
        except Exception:
            return   # page navigated mid-scan

        # Emit findings — dedupe touch targets to top 5 offenders per page
        for t in audit["raw_template"]:
            r.FAIL(
                f"[{name}] RAW TEMPLATE SYNTAX rendered as visible text in "
                f"<{t['parent']}{'.' + t['cls'] if t['cls'] else ''}>: {t['text']!r} "
                f"— Django {{# #}} is SINGLE-LINE only; use {{% comment %}} ({kind})"
            )
        for i in audit["broken_imgs"]:
            r.FAIL(f"[{name}] broken <img> src={i['src']!r} alt={i['alt']!r} ({kind})")
        for m in audit["broken_media"]:
            r.FAIL(f"[{name}] broken <video> src={m['src']!r} error={m['code']} ({kind})")
        for d in audit["dup_ids"]:
            r.FAIL(f"[{name}] duplicate id='{d['id']}' — appears {d['count']}× on {d['tags']} ({kind})")
        for a in audit["no_a11y"][:10]:
            r.WARN(f"[{name}] {a['tag']}.{a['cls']} has no accessible name — screen readers see nothing: {a['html']!r} ({kind})")
        for a in audit["dead_links"]:
            r.WARN(f"[{name}] dead <a href='{a['href']}'> text={a['text']!r} — no handler, no target ({kind})")
        for f in audit["forms_no_csrf"]:
            r.FAIL(f"[{name}] POST <form action='{f['action']}'> missing {{% csrf_token %}} — every submit will 403 ({kind})")
        for m in audit["meta_missing"]:
            r.WARN(f"[{name}] missing <meta name='{m}'> ({kind})")
        for b in audit["btn_no_type"]:
            r.WARN(f"[{name}] <button>{b['text']!r} in form {b['form']!r} has no type — defaults to submit ({kind})")
        for i in audit["inputs_no_label"]:
            r.WARN(f"[{name}] <{i['tag']} type='{i['type']}' name='{i['name']}'> has no <label> or aria-label ({kind})")
        for t in audit["tiny_touch"][:5]:
            r.WARN(f"[{name}] tiny touch target <{t['tag']}>{t['text']!r} = {t['w']}×{t['h']}px (min 32) ({kind})")

        # OK badges to make it clear the checks ran and passed.
        clean = (not audit["broken_imgs"] and not audit["broken_media"]
                 and not audit["dup_ids"] and not audit["forms_no_csrf"]
                 and not audit["raw_template"])
        if clean:
            r.OK(f"[{name}] health audit: images/media/ids/csrf all clean ({kind})")

    def _scan_internal_links(self, page, base, r, kind, name):
        """
        Collect every internal <a href> on the page and HEAD each one exactly
        once across the whole run (dedupe on self._checked_links). Catches
        broken navigation links, typo'd URLs, and 404'd category slugs.
        """
        if not hasattr(self, "_checked_links"):
            self._checked_links = {}   # url -> status
        try:
            links = page.evaluate("""(base) => {
              const out = new Set();
              document.querySelectorAll('a[href]').forEach(a => {
                const h = a.getAttribute('href') || '';
                if (!h) return;
                if (h.startsWith('#')) return;
                if (h.startsWith('mailto:') || h.startsWith('tel:') || h.startsWith('javascript:')) return;
                if (h.startsWith('http') && !h.startsWith(base)) return;   // external
                out.add(new URL(h, base + '/').href);
              });
              return [...out];
            }""", base)
        except Exception:
            return

        import urllib.request, urllib.error
        broken = []
        for url in links:
            if url in self._checked_links:
                status = self._checked_links[url]
            else:
                try:
                    req = urllib.request.Request(url, method="HEAD")
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        status = resp.status
                except urllib.error.HTTPError as e:
                    status = e.code
                except Exception:
                    # Some servers refuse HEAD; retry GET.
                    try:
                        req = urllib.request.Request(url, method="GET")
                        with urllib.request.urlopen(req, timeout=6) as resp:
                            status = resp.status
                    except urllib.error.HTTPError as e:
                        status = e.code
                    except Exception:
                        status = 0
                self._checked_links[url] = status
            if status >= 400 or status == 0:
                broken.append((url, status))
        for url, status in broken:
            r.FAIL(f"[{name}] internal link {url} → HTTP {status or 'unreachable'} ({kind})")
        if links and not broken:
            r.OK(f"[{name}] {len(links)} internal links all resolve 2xx/3xx ({kind})")

    def _scan_dashboard_panels(self, page, base, r, kind):
        """
        Click every side-nav tab on the customer dashboard, verify the
        matching panel becomes visible and no other stays visible. Catches
        the class where a tab silently stops switching after JS refactor.
        """
        if not self._goto(page, base + "/dashboard/"):
            return
        page.wait_for_timeout(400)
        tabs = page.locator('.dash-nav-item[data-nav]').element_handles()
        seen = set()
        broken = []
        for t in tabs:
            data = t.get_attribute("data-nav")
            if not data or data in seen:
                continue
            seen.add(data)
            try:
                t.click(timeout=3000)
                page.wait_for_timeout(200)
            except Exception as e:
                broken.append(f"{data}: click failed {str(e)[:60]}")
                continue
            visible = page.evaluate("""(target) => {
              const panels = [...document.querySelectorAll('.dash-panel[data-panel]')];
              const wanted = panels.find(p => p.dataset.panel === target);
              if (!wanted) return {missing: true};
              const wantedShown = getComputedStyle(wanted).display !== 'none';
              const othersShown = panels
                .filter(p => p.dataset.panel !== target)
                .filter(p => getComputedStyle(p).display !== 'none')
                .map(p => p.dataset.panel);
              return {wantedShown, othersShown};
            }""", data)
            if visible.get("missing"):
                broken.append(f"{data}: no panel with data-panel='{data}'")
            elif not visible.get("wantedShown"):
                broken.append(f"{data}: clicked but panel stayed hidden")
            elif visible.get("othersShown"):
                broken.append(f"{data}: other panels stayed open: {visible['othersShown']}")
        for b in broken:
            r.FAIL(f"[dashboard tabs] {b} ({kind})")
        if seen and not broken:
            r.OK(f"[dashboard tabs] {len(seen)} tabs each show their own panel exclusively ({kind})")

    def _scan_cart_flow(self, page, base, r, kind):
        # Land on home page as the logged-in customer, verify the zone popup
        # is present in DOM (it is; visible when checkout is invoked), and
        # smoke-test adding one item to the cart.
        if not self._goto(page, base + "/"):
            return
        page.wait_for_timeout(1200)
        page.evaluate("() => document.getElementById('products')?.scrollIntoView({block:'start'})")
        page.wait_for_timeout(600)
        try:
            page.locator(".btn-add-cart").first.click(timeout=4000)
        except Exception as e:
            r.WARN(f"[/ cart] couldn't click Add to Cart: {e}")
            return
        page.wait_for_timeout(400)
        count = page.evaluate("() => Number(document.getElementById('cart-count')?.textContent || 0)")
        if count >= 1:
            r.OK(f"[/ cart] Add to Cart bumped counter to {count} ({kind})")
        else:
            r.FAIL(f"[/ cart] counter didn't move after Add to Cart click ({kind})")

    # ── auth ─────────────────────────────────────────────────────────────────
    def _login_customer(self, page, base, username, password, r):
        if not self._goto(page, base + "/login/"):
            r.FAIL("customer login page didn't load")
            return False
        try:
            page.fill("#id_identifier", username)
            page.fill("#id_password",   password)
            page.click("button.auth-submit-btn")
            page.wait_for_url(base + "/dashboard/", timeout=15000)
            r.OK("customer login succeeded")
            return True
        except Exception as e:
            landed = page.url or "(no url)"
            err_text = ""
            try:
                el = page.locator(".auth-error").first
                if el.count():
                    err_text = el.inner_text(timeout=500).strip()[:120]
            except Exception:
                pass
            r.FAIL(f"customer login failed at {landed}"
                   f"{' — page error: ' + err_text if err_text else ''}"
                   f" ({str(e).splitlines()[0][:120]})")
            return False

    def _login_admin(self, page, base, username, password, r):
        if not self._goto(page, base + "/godpanel/login/"):
            r.FAIL("admin login page didn't load")
            return False
        try:
            page.fill("input[name=username]", username)
            page.fill("input[name=password]", password)
            page.click("input[type=submit]")
            page.wait_for_load_state("domcontentloaded", timeout=8000)
            if "/godpanel/login" in page.url:
                r.FAIL("admin login rejected the credentials")
                return False
            r.OK("admin login succeeded")
            return True
        except Exception as e:
            r.FAIL(f"admin login failed: {str(e).splitlines()[0][:200]}")
            return False

    def _scan_admin(self, page, base, r, kind):
        # Singleton settings pages that we know had the iframe-eating-Save bug.
        for slug, label in [
            ("sitesettings",  "Site Settings"),
            ("aboutpage",     "About Page"),
            ("deliveryinfo",  "Delivery Info"),
            ("contactpage",   "Contact Page"),
            ("policypage",    "Policies Page"),
            ("vacancypage",   "Vacancy Page"),
            ("smssettings",   "SMS Settings"),
        ]:
            url = f"{base}/godpanel/core/{slug}/1/change/"
            if not self._goto(page, url):
                r.FAIL(f"[admin {label}] didn't load")
                continue
            page.wait_for_timeout(400)
            m = page.evaluate("""() => {
              const btn = document.querySelector('input[name="_save"]');
              if (!btn) return {found: false};
              const rect = btn.getBoundingClientRect();
              const cs = getComputedStyle(btn);
              return {
                found: true,
                width: Math.round(rect.width),
                height: Math.round(rect.height),
                display: cs.display,
                visibility: cs.visibility,
                inDocFlow: rect.width > 0 && rect.height > 0,
              };
            }""")
            if not m["found"]:
                r.FAIL(f"[admin {label}] no Save button element in DOM")
            elif not m["inDocFlow"]:
                r.FAIL(f"[admin {label}] Save button has 0 size (display={m['display']}, vis={m['visibility']})")
            else:
                r.OK(f"[admin {label}] Save button visible ({m['width']}×{m['height']}px, {kind})")

        # One product change form as a sanity check on non-singleton pages.
        pid = page.evaluate("""async (base) => {
          const r = await fetch(base + '/godpanel/core/product/');
          const html = await r.text();
          const m = html.match(/\\/godpanel\\/core\\/product\\/(\\d+)\\/change\\//);
          return m ? Number(m[1]) : null;
        }""", base)
        if pid:
            if self._goto(page, f"{base}/godpanel/core/product/{pid}/change/"):
                has = page.locator('input[name="_save"]').count()
                if has:
                    r.OK(f"[admin Product #{pid}] Save button present ({kind})")
                else:
                    r.FAIL(f"[admin Product #{pid}] Save button missing")
