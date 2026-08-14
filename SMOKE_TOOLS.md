# Smoke Tools — Portable Django Bug-Hunt Suite

Two management commands (`crawl_smoke`, `browser_smoke`) that catch bugs
before they ship. Drop them into any Django project. Both print findings to
stdout with `[OK]/[WARN]/[FAIL]` and exit with a fail-count so CI can gate.

---

## Files to copy

    core/management/commands/crawl_smoke.py     # HTTP-only, fast (~8s)
    core/management/commands/browser_smoke.py   # real Chromium (~30s)
    requirements.txt: add   requests>=2.31   playwright
    .gitignore:  add   smoke_report.html   smoke_screens/

After adding `playwright`:

    playwright install chromium         # ~200MB, one-time

Rename the `ADMIN_SEEDS`, `PUBLIC_SEEDS`, and singleton-slug list inside
each file to match the new project's URL layout.

---

## crawl_smoke — HTTP crawler

Multi-threaded `requests` sweep. No JavaScript.

**Catches:** HTTP 5xx anywhere · admin change page missing `_save` button ·
runaway `<iframe>` in response · missing `<title>` · multiple `<h1>` ·
404 on internal links · auth-required page 200-ing to anonymous ·
authenticated response with public `Cache-Control` · asset 404s (CSS, JS,
img) · slow pages (>1500 ms) · dead internal `#anchor` links · server
exceptions logged to your `ErrorLog` model during the run.

**Emits:** `smoke_report.html` — dark-theme dashboard, sorted worst-first,
sortable table with status pill + response-time bar, expandable
tracebacks.

**Usage:**

    # terminal 1
    python manage.py runserver 8009

    # terminal 2
    python manage.py crawl_smoke \
        --url http://127.0.0.1:8009 \
        --login-as 9841234567 --login-password DEV_PASS \
        --admin-user admin --admin-password 'ADMIN_PASS' \
        --threads 6 --report smoke_report.html

---

## browser_smoke — Playwright deep scan

Real headless Chromium. Two viewports (`1280x800` desktop, `375x812`
mobile) × three roles (anon / customer / admin).

**Catches things `requests` cannot:** JS console errors and uncaught
exceptions (`pageerror`) · network 404s and 5xx surfaced by the loading
page · horizontal scroll AND the widest offending element (tag + class +
width) · elements hidden by runtime CSS/JS (marquee, hero, save button
computed dimensions) · SEO tags at runtime (skips `noindex` pages) ·
form fields with no accessible label (skips hidden modals, respects
`<label>`, `aria-label`, placeholder) · mobile tap targets < 24×24 on
button-shaped anchors (respects WCAG 2.5.5 inline-text exemption) ·
interactive flows: filter tabs cycle distinct card counts, cart drawer
opens, add-to-cart bumps counter, register form country/phone geometry,
admin Save button has real width/height on every singleton, empty-form
validation shows error not 500 · full OTP forgot-password round-trip:
request code → read from DB → verify → reset → restore password ·
screenshots into `smoke_screens/`.

**Usage:**

    python manage.py browser_smoke \
        --url http://127.0.0.1:8009 \
        --user 9841234567 --user-pass DEV_PASS \
        --admin admin --admin-pass 'ADMIN_PASS'

Exit code = number of `FAIL`s, so `if browser_smoke; then git push; fi`
works.

---

## Recommended pre-deploy ritual

    python manage.py runserver 8009 &
    python manage.py crawl_smoke   --url http://127.0.0.1:8009 [...] && \
    python manage.py browser_smoke --url http://127.0.0.1:8009 [...] && \
    git push origin main

Both green in under a minute → ship. Any FAIL prints the URL and often
the element.

---

## Ops notes

* Django `≥ 5.2`. `crawl_smoke` needs `requests`, `browser_smoke` needs
  `playwright` + a Chromium install.
* On Windows the tools force `sys.stdout` to UTF-8 (Chromium prints
  em-dashes and box-drawing that crash `cp1252`).
* `browser_smoke` sets `DJANGO_ALLOW_ASYNC_UNSAFE=true` so ORM queries
  from inside Playwright's event loop work. This is a dev tool, not a
  live handler — the env only lives inside the command.
* `browser_smoke` clears the Django cache on start so login rate-limits
  don't false-fail runs.
* Both tools reuse the target's own `ErrorLog` model to pull tracebacks
  written during the run into the report — if you don't have that model,
  delete the `_recent_errorlog` calls or point them at Sentry.

---

## What each check is worth

| Bug class                                   | Caught by      |
| ------------------------------------------- | -------------- |
| HTTP 500 anywhere                           | crawl_smoke    |
| Broken CSS/JS/image (asset 404)             | crawl_smoke    |
| Private page 200-ing to anonymous           | crawl_smoke    |
| Authenticated response is CDN-cacheable     | crawl_smoke    |
| Slow page (>1.5s local)                     | crawl_smoke    |
| Dead internal anchor                        | crawl_smoke    |
| Missing/wrong `<title>`, multiple `<h1>`    | both           |
| Missing meta description / og:image         | browser_smoke  |
| JavaScript runtime error                    | browser_smoke  |
| Element hidden by CSS/JS (marquee, save)    | browser_smoke  |
| Horizontal scroll + widest offender         | browser_smoke  |
| Form fields with no accessible name         | browser_smoke  |
| Tap target < 24×24 on mobile                | browser_smoke  |
| Filter tabs don't actually filter           | browser_smoke  |
| Cart / drawer / modal doesn't open          | browser_smoke  |
| Country/phone geometry wrong                | browser_smoke  |
| Full OTP reset flow broken                  | browser_smoke  |
| Race conditions from concurrent requests    | crawl_smoke    |

---

## What still falls through (be honest)

* Copy quality ("this word is wrong", "this sounds condescending")
* Design taste ("this looks ugly")
* Novel bug classes nobody added a check for
* Cross-tab / multi-window race conditions
* Real-world networks (only tests localhost)

For those, watch `ErrorLog` + Gmail alerts in production.
