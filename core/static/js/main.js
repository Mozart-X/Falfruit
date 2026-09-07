/* ─────────────────────────────────────────────────────────────────────────
   Falfruit – main.js
   ───────────────────────────────────────────────────────────────────────── */

(function() {
"use strict";

// ── CONFIG ────────────────────────────────────────────────────────────────
const ROOT = document.getElementById("app-root");
const WHATSAPP = ROOT.dataset.whatsapp || "";

// ── CART STATE ────────────────────────────────────────────────────────────
const CART_TTL = 6 * 60 * 60 * 1000; // 6 hours
let cart = [];

// ── PRICING EXTRAS STATE ──────────────────────────────────────────────────
let extrasData = [];  // [{id, name, price}] — loaded from window.PRICING_EXTRAS, always applied
try {
  const savedCart = localStorage.getItem("falfruit_cart");
  const savedAt   = parseInt(localStorage.getItem("falfruit_cart_ts") || "0");
  if (savedCart && (Date.now() - savedAt) < CART_TTL) {
    cart = JSON.parse(savedCart);
  } else {
    localStorage.removeItem("falfruit_cart");
    localStorage.removeItem("falfruit_cart_ts");
  }
} catch (e) {
  // Silent fail for cart loading
}

// ── UTILS ─────────────────────────────────────────────────────────────────
function debounce(fn, ms) {
  let timer;
  return function(...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), ms);
  };
}

function escapeHTML(str) {
  if (str === null || str === undefined) return "";
  return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");
}

function showToast(message, type = "premium") {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    document.body.appendChild(container);
  }

  // No stacking — replace any existing toast immediately
  container.innerHTML = "";

  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  toast.innerHTML = `
    <div class="toast-content">
      <span class="toast-icon">${type === 'error' ? '✖' : '✨'}</span>
      <span class="toast-msg">${escapeHTML(message)}</span>
    </div>
  `;

  container.appendChild(toast);
  setTimeout(() => toast.classList.add("show"), 10);
  setTimeout(() => {
    toast.classList.remove("show");
    setTimeout(() => toast.remove(), 300);
  }, 2000);
}

// ── NAV SCROLL ────────────────────────────────────────────────────────────
(function() {
  var navbar    = document.getElementById("navbar");
  var hero      = document.getElementById("hero") || document.querySelector(".page-hero--about");
  // Cache threshold — hero height never changes during scroll, only on resize.
  // Reading hero.offsetHeight inside the scroll handler forces a synchronous
  // layout flush on every scroll event (60+ times/sec) = main-thread jank.
  // Non-hero pages: threshold=0 so nav is always solid (scrollY >= 0 is always true)
  var threshold = hero ? hero.offsetHeight - 60 : 0;

  function checkNav() {
    // Pages WITHOUT a full-height hero (contact, info, vacancy, dashboard,
    // login, register, forgot-password, order tracking): the page starts
    // with light content flush under the nav — the transparent-nav look
    // is unreadable there, so always force .scrolled.
    // Pages WITH a hero: only flip .scrolled when a REAL measured hero has
    // been scrolled past. Guarding on threshold > 60 stops Samsung Internet's
    // phantom scroll from flashing the solid nav while hero.offsetHeight is
    // still 0 during first layout.
    if (!hero) {
      navbar.classList.add("scrolled");
      return;
    }
    navbar.classList.toggle("scrolled", threshold > 60 && window.scrollY >= threshold);
  }

  function updateThreshold() {
    threshold = hero ? hero.offsetHeight - 60 : 0;
    checkNav();
  }

  // On non-hero pages threshold is 0 so we can set scrolled immediately.
  // On the home page defer to pageshow — hero.offsetHeight may be 0 at parse time.
  if (!hero) checkNav();

  window.addEventListener("scroll", checkNav, { passive: true });

  document.addEventListener("visibilitychange", function() {
    if (document.visibilityState === "visible") updateThreshold();
  });
  window.addEventListener("pageshow", updateThreshold);
  window.addEventListener("resize", debounce(updateThreshold, 80), { passive: true });
})();

// ── NAV HEIGHT → CSS VARIABLE ─────────────────────────────────────────────
// CSS sets --nav-height correctly at each breakpoint (see main.css :root rules).
// JS only overrides on resize to catch any edge cases (e.g. orientation change,
// unusual DPR, or custom logo that doesn't match the CSS-calculated defaults).
(function () {
  var nav = document.getElementById('navbar');
  if (!nav) return;
  function syncNavHeight() {
    var h = nav.offsetHeight;
    if (h > 0) document.documentElement.style.setProperty('--nav-height', h + 'px');
  }
  window.addEventListener('load', syncNavHeight);
  window.addEventListener('resize', syncNavHeight, { passive: true });
})();

// ── HERO VIDEO ────────────────────────────────────────────────────────────
(function initHeroVideo() {
  var hero = document.getElementById("hero");
  if (!hero) return;
  if (hero.dataset.videoEnabled !== "true") return;

  // Only skip if the user explicitly opted into data saving.
  // effectiveType '2g' is too aggressive — Chrome classifies many mobile connections
  // (especially in Nepal) as '2g' based on RTT, killing video even on usable connections.
  // If video truly can't buffer, the stalled/error handlers fall back to photos.
  var conn = navigator.connection || {};
  if (conn.saveData) return;

  var isMobile   = window.innerWidth <= 768;
  var mobileRaw  = (hero.dataset.videosMobile || "").trim();
  var desktopRaw = (hero.dataset.videos || "").trim();
  var raw        = (isMobile && mobileRaw) ? mobileRaw : desktopRaw;
  if (!raw) return;
  var urls = raw.split("|").filter(Boolean);
  if (!urls.length) return;

  var url        = urls[Math.floor(Math.random() * urls.length)];
  var originalBg = hero.getAttribute("style") || "";

  // ── Per-clip settings (admin: Hero Video → speed / hold last frame) ────────
  // Keyed by the same /media/ URL data-videos carries. A clip with a one-off
  // action — someone tipping berries into a bowl — looks absurd looping, so it
  // can be told to play once and hold on its final frame instead.
  var VID_SETTINGS = (function () {
    var el = document.getElementById("hero-video-settings");
    if (!el) return {};
    try { return JSON.parse(el.textContent) || {}; } catch (e) { return {}; }
  })();

  var playRate = 1, holdLastFrame = false;

  function applyClipSettings(u) {
    var s = VID_SETTINGS[u] || {};
    var r = parseFloat(s.rate);
    // Clamp defensively: the model validates 0.25-2, but a stale cached page
    // could carry anything and playbackRate = 0 freezes the hero silently.
    playRate = (isFinite(r) && r > 0) ? Math.min(Math.max(r, 0.25), 4) : 1;
    holdLastFrame = !!s.hold;
  }
  applyClipSettings(url);

  // load() resets playbackRate to 1, so it has to be re-applied on every
  // readiness event rather than set once at creation.
  function pushRate(v) { try { if (v) v.playbackRate = playRate; } catch (e) {} }
  var XFADE      = 2.0;   // dissolve duration (seconds)
  var PRESTART   = 3.0;   // start idle playing this many seconds before dissolve begins
  var crossfading = false;
  var prestarted  = false;
  var revealed    = false;
  var active, idle, io;

  function makeVid(zIdx) {
    var v = document.createElement("video");
    v.className   = "hero-video-bg";
    // muted + playsinline must be set BOTH as property and attribute for iOS Safari
    v.muted       = true;
    v.setAttribute("muted", "");
    v.playsInline = true;
    v.setAttribute("playsinline", "");
    v.setAttribute("webkit-playsinline", "");
    // Only the active layer (zIdx 1) fetches eagerly. The idle crossfade layer
    // uses preload="none" — without this BOTH elements downloaded the full
    // video on page load (double bandwidth). By the time the idle layer's
    // play() fires at PRESTART, the file is in the HTTP cache anyway.
    v.preload = zIdx === 1 ? "auto" : "none";
    // Set src directly — iOS Safari often ignores <source> child elements
    // on dynamically created video elements
    v.src = url;
    v.style.opacity    = "0";
    v.style.zIndex     = zIdx;
    v.style.willChange = "opacity";
    v.style.transform  = "translateZ(0)";
    v.playbackRate     = playRate;
    // Re-assert on every readiness event: load() and a source swap both reset
    // playbackRate back to 1, which silently discards the admin's setting.
    v.addEventListener("loadeddata", function () { pushRate(v); });
    v.addEventListener("canplay",    function () { pushRate(v); });
    v.addEventListener("play",       function () { pushRate(v); });
    return v;
  }

  function restorePhoto() {
    // There may be no photo to restore. With every HeroPhoto inactive the hero
    // has no --hero-bg and no data-photos, so removing the <video> elements
    // trades a video that might still recover for a permanently bare gradient.
    // In that case keep the elements and let the retries keep working.
    var hasPhotoFallback = !!((hero.dataset.photos || "").trim() ||
                              (hero.dataset.photosMobile || "").trim() ||
                              hero.style.getPropertyValue("--hero-bg"));
    if (!hasPhotoFallback) return;

    if (io) io.disconnect();
    if (active) active.remove();
    if (idle)   idle.remove();
    hero.style.cssText = originalBg;
    // Remove any solid bg-color set during video reveal so the hero never stays green
    hero.style.removeProperty("background-color");
  }

  function onTimeUpdate() {
    if (this !== active || !this.duration) return;
    // "Hold last frame" clips never cross-fade — the whole point is that they
    // stop, so there is no second cycle to dissolve into.
    if (holdLastFrame) return;
    var remaining = this.duration - this.currentTime;
    // remaining is media time; XFADE/PRESTART are wall-clock seconds. At 0.5x
    // speed a 3s prestart must begin 6 media-seconds out, so scale by the rate.
    if (this.duration < (XFADE + PRESTART + 1) * playRate) return; // too short

    // Phase 1 — pre-start idle (opacity 0, already rendering frames)
    // so there is zero decode lag when the dissolve begins
    if (!prestarted && remaining <= PRESTART * playRate) {
      prestarted = true;
      idle.style.transition = "none";
      idle.style.opacity    = "0";
      idle.play().catch(function() {});
    }

    // Phase 2 — dissolve: idle is already playing, just fade the layers
    if (!crossfading && remaining <= XFADE * playRate) {
      // ...unless it is NOT actually playing. idle carries preload="none", and
      // its prestart play() is caught silently, so on a slow connection the
      // dissolve could fade a rendering video out and a BLANK element in —
      // the hero going empty part-way through, with no error anywhere.
      // Loop the current clip instead; the crossfade can happen next time.
      if (idle.readyState < 3 || idle.paused) {
        this.currentTime = 0;
        prestarted = false;
        return;
      }
      crossfading = true;
      // Snap idle fully visible underneath (no flash — it's already playing)
      idle.style.transition = "none";
      idle.style.opacity    = "1";
      // Smoothly fade active out on top
      active.style.transition = "opacity " + XFADE + "s ease-in-out";
      active.style.opacity    = "0";

      setTimeout(function() {
        active.pause();
        var tmp = active; active = idle; idle = tmp;
        active.style.zIndex = "1";
        idle.style.zIndex   = "0";
        crossfading = false;
        prestarted  = false;
        // Seek idle back to start — video stays fully buffered (no re-fetch),
        // so the next prestart play() fires instantly with no decode lag.
        idle.currentTime = 0;
      }, XFADE * 1000 + 100);
    }
  }

  var vidA = makeVid(1);  // active — rendered on top
  var vidB = makeVid(0);  // idle   — behind

  // Reveal active on first "playing" — NOT "canplay".
  // iOS Safari fires canplay as a data-buffering signal even when autoplay is blocked.
  // Using canplay caused: photos stopped → video revealed → video actually blocked → black frame.
  // "playing" only fires when the browser is genuinely rendering video frames, so if iOS
  // blocks autoplay this handler never runs and the photo slideshow keeps going as fallback.
  vidA.addEventListener("playing", function onReveal() {
    if (revealed) return;
    revealed = true;
    vidA.removeEventListener("playing", onReveal);
    vidA.style.transition = "opacity 1.4s ease";
    vidA.style.opacity    = "1";
    // Hand off: fade out photo layers that were showing while video loaded
    if (typeof window._heroPhotoStop === "function") window._heroPhotoStop();
    // Remove the CSS background photo — prevents it from bleeding through during video crossfades.
    // (at crossfade midpoint both videos are ~50% opacity → bg bleeds through at ~25%)
    // The bg is set via --hero-bg CSS variable on the inline style, so removeProperty is required.
    hero.style.removeProperty("--hero-bg");
    hero.style.backgroundColor = "#0a2e18"; /* dark green solid fallback behind videos */
  });
  vidA.addEventListener("loadedmetadata", function() {
    if (this.videoHeight > this.videoWidth) this.classList.add("is-portrait");
  });
  vidA.addEventListener("stalled", function() {
    // Only call load() when paused (not mid-play-attempt).
    // If play() is pending, active.paused = false — calling load() here aborts
    // the pending play() with AbortError → restorePhoto() → green hero on mobile.
    setTimeout(function() { if (active && active.readyState < 3 && active.paused) active.load(); }, 3000);
  });
  vidB.addEventListener("stalled", function() {
    setTimeout(function() { if (idle && idle.readyState < 3 && idle.paused) idle.load(); }, 3000);
  });
  vidA.addEventListener("timeupdate", onTimeUpdate);
  vidB.addEventListener("timeupdate", onTimeUpdate);

  // Nothing loops these. Looping is a side effect of the crossfade swap, and
  // onTimeUpdate bails out entirely when duration < XFADE+PRESTART+1 (6s) —
  // so any clip shorter than that played ONCE and froze on its last frame
  // forever, looking exactly like a broken video. 7660916-hd (5.12s) is active
  // right now and does this every time it is picked.
  function onEnded() {
    if (this !== active || crossfading) return;
    if (holdLastFrame) return;   // freeze on the final frame until reload
    this.currentTime = 0;
    this.play().catch(function () {});
  }
  vidA.addEventListener("ended", onEnded);
  vidB.addEventListener("ended", onEnded);
  // A failing source should cost us that SOURCE, not the whole hero. This used
  // to call restorePhoto() directly, which removes both <video> elements — so
  // one unreachable file killed the video permanently and the watchdog below
  // had nothing left to retry with.
  vidA.addEventListener("error", function () {
    if (revealed) return;
    if (hasUntriedSource()) { tryAnotherSource(); return; }
    restorePhoto();
  });
  // The idle layer only matters at crossfade time, and Phase 2 already refuses
  // to dissolve into a layer that is not playing. Tearing the hero down because
  // the BACKGROUND layer failed threw away a video the visitor was watching.
  vidB.addEventListener("error", function () { /* handled by the Phase 2 guard */ });

  window.addEventListener("offline", restorePhoto, { once: true });

  var playAttempted = false;

  function resumeVideo() {
    if (!active) return;
    if (active.readyState >= 2) {
      // Data still buffered — just call play()
      active.play().catch(function(err) {
        // NotAllowedError = Low Power Mode / user policy — leave the video element
        // in place so the next gesture can retry. Any other error → photo fallback.
        if (!err || err.name !== 'NotAllowedError') restorePhoto();
      });
    } else if (active.paused) {
      // Video is genuinely paused (not mid-play-attempt) and data was unloaded —
      // reload then wait for canplay before calling play().
      // IMPORTANT: only call load() when paused=true. If play() is already pending
      // (paused=false, readyState still low), calling load() aborts the pending
      // play() with AbortError which hits restorePhoto() and kills the video on Android.
      active.load();
      active.addEventListener('canplay', function onResume() {
        active.removeEventListener('canplay', onResume);
        active.play().catch(function(err) {
          if (!err || err.name !== 'NotAllowedError') restorePhoto();
        });
      }, { once: true });
    }
    // readyState < 2 && !paused → play() is still pending, do nothing
  }

  document.addEventListener("visibilitychange", function() {
    if (!active || !revealed) return;
    if (document.hidden) {
      active.pause();
    } else {
      resumeVideo();
    }
  });

  if ("IntersectionObserver" in window) {
    io = new IntersectionObserver(function(entries) {
      if (!active || !revealed) return;
      if (entries[0].isIntersecting) resumeVideo();
      else active.pause();
    }, { threshold: 0.05 });
    io.observe(hero);
  }

  active = vidA;
  idle   = vidB;
  hero.insertBefore(vidB, hero.firstChild);
  hero.insertBefore(vidA, hero.firstChild);

  function retryOnGesture() {
    function onGesture() {
      document.removeEventListener('touchstart', onGesture, true);
      document.removeEventListener('click',      onGesture, true);
      playAttempted = true;
      vidA.play().catch(function () {
        if (hasUntriedSource()) tryAnotherSource(); else restorePhoto();
      });
    }
    document.addEventListener('touchstart', onGesture, { capture: true, once: true });
    document.addEventListener('click',      onGesture, { capture: true, once: true });
  }

  function startVideo() {
    if (playAttempted) return;
    playAttempted = true;
    var p = vidA.play();
    if (p !== undefined) {
      p.catch(function(err) {
        playAttempted = false;
        if (err && err.name === 'NotAllowedError') {
          // Policy block (Low Power Mode etc.) — retry on first tap
          retryOnGesture();
        } else if (hasUntriedSource()) {
          // A dead or undecodable file should cost us that FILE, not the hero.
          // This branch used to go straight to restorePhoto(), which removes
          // both <video> elements — so the retry below had nothing left to work
          // with and the hero sat on the bare gradient for the whole visit.
          tryAnotherSource();
        } else {
          // Every source failed → give the photo layer its chance
          restorePhoto();
        }
      });
    }
  }

  // ── Watchdog ──────────────────────────────────────────────────────────────
  // Every failure path above assumes the photo slideshow is there to fall back
  // to. It usually is not: with no active HeroPhoto the hero has no --hero-bg
  // and no data-photos, so a video that never starts leaves a bare green box.
  // That is the "sometimes the video doesn't work on refresh" report.
  //
  // Nothing here fires an error in that case — play() simply never resolves
  // into a "playing" event (a stalled fetch, decode contention, Low Power
  // Mode). So watch the outcome rather than the errors: if no frame has been
  // rendered in time, reload and try the OTHER video before giving up.
  var triedUrls = [url];

  function hasUntriedSource() {
    for (var i = 0; i < urls.length; i++) {
      if (triedUrls.indexOf(urls[i]) === -1) return true;
    }
    return false;
  }

  function tryAnotherSource() {
    if (revealed || !active) return;
    var next = null;
    for (var i = 0; i < urls.length; i++) {
      if (triedUrls.indexOf(urls[i]) === -1) { next = urls[i]; break; }
    }
    if (next === null) { restorePhoto(); return; }   // every source failed
    triedUrls.push(next);
    applyClipSettings(next);
    // Both layers must share a source or the crossfade dissolves to a
    // different clip than the one on screen.
    vidB.src = next;
    vidA.src = next;
    vidA.load();
    playAttempted = false;
    // Wait for data before play(). Calling play() straight after load() makes
    // the browser reject it with AbortError ("interrupted by a new load
    // request") — which counted as another failure and burned the last source.
    vidA.addEventListener("canplay", function onReady() {
      vidA.removeEventListener("canplay", onReady);
      startVideo();
    }, { once: true });
  }

  // "Not revealed yet" is NOT the same as "stuck" — a slow connection may be
  // buffering perfectly well, and swapping the source there calls load(), which
  // throws away that progress and restarts from zero. Only intervene when the
  // clip has genuinely gone nowhere: no frames decoded AND no playback position.
  function isStuck() {
    return !revealed && active && active.currentTime === 0 && active.readyState < 3;
  }

  // 6s: enough for a slow Nepali mobile connection to decode a first frame of a
  // ~1.5MB clip, short enough that a dead hero self-heals before the visitor
  // has finished reading the headline.
  setTimeout(function () { if (isStuck()) tryAnotherSource(); }, 6000);
  setTimeout(function () { if (isStuck()) tryAnotherSource(); }, 13000);

  // Mobile (especially iOS): play immediately after DOM insertion — no delay.
  // Desktop: defer to idle so video doesn't compete with critical page resources.
  if (isMobile) {
    startVideo();
  } else if ("requestIdleCallback" in window) {
    requestIdleCallback(startVideo, { timeout: 1500 });
  } else {
    setTimeout(startVideo, 300);
  }
})();

// ── HERO PHOTO SLIDESHOW ──────────────────────────────────────────────────
(function initHeroPhotoSlideshow() {
  var hero = document.getElementById("hero");
  if (!hero) return;

  var isMobile    = window.innerWidth <= 768;
  var mobileRaw   = (hero.dataset.photosMobile || "").trim();
  var desktopRaw  = (hero.dataset.photos || "").trim();
  // Strict device split — no fallback from desktop to mobile.
  // "Desktop only" photos must not appear on phone even when mobileRaw is empty.
  var raw         = isMobile ? mobileRaw : desktopRaw;
  if (!raw) return;

  var urls = raw.split("|").filter(Boolean);
  if (urls.length < 1) return;

  // Always show photos on first load — if video is also enabled, the video canplay
  // handler calls window._heroPhotoStop() to hand off cleanly once the video is ready.
  var isLowTier = document.documentElement.classList.contains("tier-low");

  // Shuffle for randomness — keep index 0 fixed (it matches the preloaded fallback image)
  for (var i = urls.length - 1; i > 1; i--) {
    var j = 1 + Math.floor(Math.random() * i);
    var tmp = urls[i]; urls[i] = urls[j]; urls[j] = tmp;
  }

  var INTERVAL   = 5000; // ms between slides
  var FADE_MS    = 1600; // cross-fade duration
  var idx        = 0;
  var timer      = null;
  var paused     = false;

  // Two img layers — A/B flip for seamless cross-fade
  function makeLayer(zIndex) {
    var img = document.createElement("img");
    img.className = "hero-photo-bg";
    img.style.zIndex = zIndex;
    img.style.opacity = "0";
    img.setAttribute("aria-hidden", "true");
    img.setAttribute("decoding", "async");
    return img;
  }

  // z-index 1/2 — sit above video layers (vidB=0, vidA=1) but below hero-left (z-index 5)
  // advance() also uses 1/2 so these stay consistent throughout the slideshow
  var layerA = makeLayer(1);
  var layerB = makeLayer(2);
  hero.insertBefore(layerA, hero.firstChild);
  hero.insertBefore(layerB, hero.firstChild);

  var active = layerB;  // starts on top
  var behind = layerA;

  function preload(url, cb) {
    var img = new Image();
    img.onload = cb;
    img.onerror = cb; // still advance on error
    img.src = url;
  }

  function showSlide(url, layer, onReady) {
    // Set handlers before src — if image is cached, onload may fire synchronously
    // during src assignment and beat the handler assignment on some mobile browsers.
    layer.onload = onReady;
    layer.onerror = onReady;
    layer.src = url;
  }

  function advance() {
    if (paused) return;
    var nextIdx  = (idx + 1) % urls.length;
    var nextUrl  = urls[nextIdx];
    var incoming = behind; // swap roles
    var outgoing = active;

    // Load next image into the behind layer, then cross-fade
    showSlide(nextUrl, incoming, function() {
      // Bring incoming to front and fade in — keep outgoing at full opacity
      // so combined brightness stays at 100% throughout (no dark dip)
      incoming.style.zIndex     = "2";
      outgoing.style.zIndex     = "1";
      outgoing.style.transition = "none";
      outgoing.style.opacity    = "1";
      incoming.style.transition = "opacity " + (FADE_MS / 1000) + "s ease";
      incoming.style.opacity    = "1";

      // Once incoming is fully visible, hide outgoing
      var _out = outgoing;
      setTimeout(function() { _out.style.opacity = "0"; }, FADE_MS);

      active = incoming;
      behind = outgoing;
      idx    = nextIdx;

      // Preload the one after next
      if (urls.length > 2) preload(urls[(nextIdx + 1) % urls.length], function() {});
    });
  }

  function startTimer() { timer = setInterval(advance, INTERVAL); }
  function stopTimer()  { if (timer) { clearInterval(timer); timer = null; } }

  // Show first slide immediately, no transition
  layerB.style.transition = "none";
  layerB.onload = function() {
    layerB.style.opacity = "1";
    startTimer();
    // Preload second
    if (urls.length > 1) preload(urls[1], function() {});
  };
  layerB.onerror = function() {
    // First image failed to load — still start the timer so remaining slides get a chance
    startTimer();
  };
  layerB.src = urls[0];  // set src last so onload/onerror are always in place first

  // Export stop function — called by video canplay to hand off cleanly
  window._heroPhotoStop = function() {
    stopTimer();
    paused = true;
    layerA.style.transition = "opacity 1.4s ease";
    layerB.style.transition = "opacity 1.4s ease";
    layerA.style.opacity = "0";
    layerB.style.opacity = "0";
    setTimeout(function() {
      if (layerA.parentNode) layerA.remove();
      if (layerB.parentNode) layerB.remove();
    }, 1500);
  };

  // Pause when tab hidden — but only restart if layers are still in DOM
  // (_heroPhotoStop removes layers; restarting after that would operate on detached nodes)
  function slideshowActive() { return !!(layerA.parentNode || layerB.parentNode); }

  document.addEventListener("visibilitychange", function() {
    if (document.hidden) { paused = true; stopTimer(); }
    else if (slideshowActive()) { paused = false; startTimer(); }
  });

  // Pause when hero scrolled out of view
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(function(entries) {
      if (entries[0].isIntersecting && slideshowActive()) { paused = false; startTimer(); }
      else { paused = true; stopTimer(); }
    }, { threshold: 0.05 }).observe(hero);
  }
})();

// ── HAMBURGER ─────────────────────────────────────────────────────────────
function toggleMenu(e) {
  if (e) e.stopPropagation();
  const ul = document.querySelector("nav ul");
  const hamburger = document.querySelector(".hamburger");
  const isOpen = ul.classList.contains("mobile-open");
  if (isOpen) {
    closeMobileMenu();
  } else {
    ul.classList.add("mobile-open");
    hamburger.classList.add("open");
    document.addEventListener("click", handleOutsideClick);
  }
}
function handleOutsideClick(e) {
  const ul = document.querySelector("nav ul");
  const hamburger = document.querySelector(".hamburger");
  if (!ul.contains(e.target) && !hamburger.contains(e.target)) closeMobileMenu();
}
function closeMobileMenu() {
  const ul = document.querySelector("nav ul");
  const hamburger = document.querySelector(".hamburger");
  ul.classList.remove("mobile-open");
  hamburger.classList.remove("open");
  // Collapse any open account dropdown so it doesn't bleed into desktop state
  ul.querySelectorAll(".nav-dropdown.active").forEach(function(d) { d.classList.remove("active"); });
  document.removeEventListener("click", handleOutsideClick);
}
// Close hamburger when any nav link is clicked — but NOT the dropdown toggle
// (tapping the toggle should expand/collapse sub-items, not close the whole menu)
document.querySelectorAll("nav ul a:not(.nav-dropdown-toggle)").forEach(function(link) {
  link.addEventListener("click", closeMobileMenu);
});

// ── iOS SCROLL LOCK ───────────────────────────────────────────────────────
// On iOS Safari, overflow:hidden alone doesn't prevent scroll AND breaks position:fixed.
// The fix: position:fixed on body + save/restore scrollY via body.style.top.
var _scrollLockCount = 0;
var _savedScrollY    = 0;

function lockBodyScroll() {
  _scrollLockCount++;
  if (_scrollLockCount === 1) {
    _savedScrollY = window.scrollY;
    document.body.style.top = "-" + _savedScrollY + "px";
    document.body.classList.add("scroll-locked");
  }
}
// Last-resort recovery. If any path ever leaves the counter above zero, the
// customer is stuck on a page that will not scroll and the only way out is a
// manual reload — which is exactly what happened after placing an order.
// Re-sync from what is ACTUALLY open on every page load.
function resyncBodyScrollLock() {
  const openEls = document.querySelectorAll(
    "#cart-drawer.open, #checkout-overlay.open, #zone-overlay.open");
  if (openEls.length === 0) {
    _scrollLockCount = 0;
    document.body.classList.remove("scroll-locked");
    document.body.style.top = "";
  }
}
document.addEventListener("DOMContentLoaded", resyncBodyScrollLock);
window.addEventListener("pageshow", resyncBodyScrollLock);   // bfcache back-nav

function unlockBodyScroll() {
  _scrollLockCount = Math.max(0, _scrollLockCount - 1);
  if (_scrollLockCount === 0) {
    document.body.classList.remove("scroll-locked");
    document.body.style.top = "";
    window.scrollTo({ top: _savedScrollY, behavior: "instant" });
  }
}

// ── CART LOGIC ────────────────────────────────────────────────────────────
function saveCart() {
  try {
    if (cart.length === 0) {
      localStorage.removeItem("falfruit_cart");
      localStorage.removeItem("falfruit_cart_ts");
    } else {
      localStorage.setItem("falfruit_cart", JSON.stringify(cart));
      localStorage.setItem("falfruit_cart_ts", Date.now());
    }
  } catch (_) {}
}

function clearCart() {
  try {
    localStorage.removeItem("falfruit_cart");
    localStorage.removeItem("falfruit_cart_ts");
  } catch (_) {}
}

function updateCartUI() {
  const countEl    = document.getElementById("cart-count");
  const listEl     = document.getElementById("cart-items-list");
  const totalEl    = document.getElementById("cart-total-amount");
  const breakdownEl = document.getElementById("cart-price-breakdown");
  const toggleBtn  = document.getElementById("cart-bill-toggle");

  // ── Badge count ───────────────────────────────────────────────────────────
  const totalItems = cart.reduce((sum, item) => sum + item.qty, 0);
  countEl.textContent = totalItems;
  countEl.style.display = totalItems > 0 ? "flex" : "none";

  const promoSection = document.getElementById("promo-section");

  if (cart.length === 0) {
    listEl.innerHTML = `<p style="text-align:center;color:var(--muted);padding:2rem;">Your cart is empty.</p>`;
    totalEl.textContent = "Rs. 0";
    if (breakdownEl) { breakdownEl.innerHTML = ""; breakdownEl.style.display = "none"; }
    if (toggleBtn) toggleBtn.style.display = "none";
    if (promoSection) promoSection.style.display = "none";
    // The promo input now sits OUTSIDE #promo-section (it opens full width
    // below the toggle row), so hiding the section no longer hides it. Without
    // this, an open promo box lingered under an empty cart.
    const promoArea = document.getElementById("promo-input-area");
    if (promoArea) promoArea.style.display = "none";
    const promoLabel = document.getElementById("promo-toggle-label");
    if (promoLabel) { promoLabel.textContent = "Promo"; promoLabel.style.color = ""; }
    window._promoData = null;
    saveCart();
    return;
  }

  if (promoSection) promoSection.style.display = "block";

  // ── Render product items ──────────────────────────────────────────────────
  listEl.innerHTML = cart.map((item, idx) => {
    const media = item.image_url
      ? `<img src="${escapeHTML(item.image_url)}" class="cart-item-img"/>`
      : `<span class="cart-item-emoji">${escapeHTML(item.emoji)}</span>`;
    return `
      <div class="cart-item">
        ${media}
        <div class="cart-item-info">
          <div class="cart-item-name">${escapeHTML(item.name)}</div>
          <div class="cart-item-price">${escapeHTML(item.price_main)} / ${escapeHTML(item.price_unit)}</div>
          <div class="cart-item-qty">
            <button class="cart-qty-btn" onclick="updateCartItemQty(${idx}, -1)">−</button>
            <span style="font-weight:700;">${item.qty}</span>
            <button class="cart-qty-btn" onclick="updateCartItemQty(${idx}, 1)">+</button>
            <button class="cart-item-remove" onclick="removeCartItem(${idx})">Remove</button>
          </div>
        </div>
      </div>`;
  }).join("");

  // ── Recompute totals from scratch — never incremental ────────────────────
  const productSubtotal = cart.reduce((sum, item) => {
    return sum + (parseInt((item.price_main || "0").replace(/\D/g, "")) || 0) * item.qty;
  }, 0);
  const extrasSubtotal = extrasData.reduce((sum, e) => sum + e.price, 0);
  const subtotal       = productSubtotal + extrasSubtotal;
  const discount       = (window._promoData && window._promoData.discount_amount) ? window._promoData.discount_amount : 0;
  const grandTotal     = Math.max(0, subtotal - discount);

  totalEl.textContent = `Rs. ${grandTotal}`;

  // ── Invoice breakdown (always rebuilt, shown/hidden via toggle button) ────
  if (breakdownEl) {
    const productRows = cart.map(item => {
      const lineTotal = (parseInt((item.price_main || "0").replace(/\D/g, "")) || 0) * item.qty;
      return `<div class="cart-breakdown-row">
        <span>${escapeHTML(item.name)} × ${item.qty} ${escapeHTML(item.price_unit)}</span>
        <span>Rs. ${lineTotal}</span>
      </div>`;
    }).join("");

    const extraRows = extrasData.length > 0
      ? `<div class="cart-breakdown-section-label cart-breakdown-section-extras">Extras</div>` +
        extrasData.map(e =>
          `<div class="cart-breakdown-row cart-breakdown-extra-row">
            <span>${escapeHTML(e.name)}</span>
            <span>Rs. ${e.price}</span>
          </div>`
        ).join("") +
        `<div class="cart-breakdown-divider"></div>`
      : `<div class="cart-breakdown-divider"></div>`;

    breakdownEl.innerHTML = `
      <div class="cart-breakdown-section-label">Products</div>
      ${productRows}
      ${extraRows}`;
  }

  // Show the toggle button whenever cart has items
  if (toggleBtn) toggleBtn.style.display = "flex";

  saveCart();

  // Sync qty display on product cards
  document.querySelectorAll("[id^='qty-']").forEach(el => {
    const id   = parseInt(el.id.split("-")[1]);
    const item = cart.find(c => c.id === id);
    el.textContent = item ? item.qty : 0;
  });
}

// Gentle haptic feedback. Android/Chrome vibrate; iOS Safari has no vibrate
// API so this is a silent no-op there — never throws.
function haptic(pattern) {
  try { if (window.navigator && navigator.vibrate) navigator.vibrate(pattern); } catch (_) {}
}
window.haptic = haptic;

// Global click delegation for dynamically added products
document.addEventListener("click", e => {
  const addBtn = e.target.closest(".btn-add-cart");
  if (addBtn) {
    e.stopPropagation();
    haptic(14);            // instant tactile confirm on the tap itself
    addToCartFromBtn(addBtn);
    return;
  }
});

function updateProductQty(id, delta) {
  // Sync all displays for this ID (e.g. main grid and hero grid)
  const els = [
    document.getElementById(`qty-${id}`),
    document.getElementById(`qty-${id}-hero`)
  ];

  let newQty = 0;
  els.forEach(el => {
    if (!el) return;
    let current = parseInt(el.textContent) || 0;
    current = Math.max(0, current + delta);
    el.textContent = current;
    newQty = current;
  });

  // If item is already in cart, keep cart in sync immediately
  const existing = cart.find(c => c.id === id);
  if (existing) {
    if (newQty === 0) {
      cart = cart.filter(c => c.id !== id);
    } else {
      existing.qty = newQty;
    }
    updateCartUI();
  }
}

// ── ANALYTICS ─────────────────────────────────────────────────────────────
// GA4 only records pageviews today, and the whole shop (browse, cart,
// checkout) happens on "/" without a navigation — so the funnel is invisible.
// These three events make it measurable. Deliberately fail-safe: if gtag is
// absent (no measurement id configured) or throws, the caller is unaffected.
function track(name, params) {
  try {
    if (typeof gtag !== "function") return;
    gtag("event", name, params || {});
  } catch (_) { /* analytics must never break a sale */ }
}

function addToCartFromBtn(btn) {
  const d = btn.dataset;
  addToCartFromEl(
    parseInt(d.id),
    d.name,
    d.emoji,
    d.imageUrl || "",
    d.price,
    d.priceMain,
    d.priceUnit,
    1  // always add 1 per click — quantity adjustable inside the cart
  );
}

function addToCartFromEl(id, name, emoji, image_url, price, price_main, price_unit, qty) {
  qty = (qty && qty > 0) ? qty : 1;

  const existing = cart.find(item => item.id === id);
  if (existing) {
    existing.qty += qty;
    showToast(`${name} added to your cart!`, "premium");
  } else {
    cart.push({ id, name, emoji, image_url, price, price_main, price_unit, qty });
    showToast(`${name} added to your cart!`, "premium");
  }

  track("add_to_cart", {
    currency: "NPR",
    value: (parseInt(String(price_main || "0").replace(/\D/g, "")) || 0) * qty,
    items: [{ item_id: String(id), item_name: name, quantity: qty }],
  });

  updateCartUI();
}

function updateCartItemQty(idx, delta) {
  cart[idx].qty = Math.max(1, cart[idx].qty + delta);
  updateCartUI();
}

function removeCartItem(idx) {
  haptic(10);
  cart.splice(idx, 1);
  updateCartUI();
}

function _resetCartSuccessView() {
  const success   = document.getElementById("cart-order-success");
  const itemsList = document.getElementById("cart-items-list");
  const footer    = document.querySelector(".cart-footer");
  if (success && success.style.display === "block") {
    success.style.display = "none";
    if (itemsList) itemsList.style.display = "";
    if (footer)    footer.style.display    = "";
  }
}

function toggleCart(forceOpen) {
  const drawer = document.getElementById("cart-drawer");
  if (!drawer) return;
  const wasOpen = drawer.classList.contains("open");
  const willOpen = forceOpen === true || (forceOpen === undefined && !wasOpen);
  if (willOpen === wasOpen) return;   // already in that state — do NOT touch
                                      // the scroll lock, or the count drifts
                                      // and the page stays frozen for good
  if (willOpen) {
    _resetCartSuccessView();
    drawer.classList.add("open");
    lockBodyScroll();
  } else {
    drawer.classList.remove("open");
    unlockBodyScroll();
  }
}

function closeCart(e) {
  if (!e || e.target.id === "cart-drawer" || e.currentTarget.classList.contains("cart-close")) {
    toggleCart(false);
  }
}

// True on phones/tablets. Programmatic focus there pops the keyboard over
// content the customer has not read yet ("Almost there!", the Welcome-back
// note) — the exact bug the data-autofocus gate fixed on plain pages, which
// re-entered here through JS focus calls. Desktop keeps the convenience.
function keyboardOnDemand() {
  // (pointer: coarse) asks whether the PRIMARY pointer is a finger. That is
  // the right question: a Windows laptop with a touchscreen reports
  // maxTouchPoints=10 while its primary pointer is a trackpad — checking
  // touch capability there suppressed the desktop convenience focus.
  return (window.matchMedia && window.matchMedia("(pointer: coarse)").matches)
      || window.innerWidth < 900;
}

function startCheckout() {
  if (cart.length === 0) return;

  track("begin_checkout", {
    currency: "NPR",
    items: cart.map(function (i) {
      return { item_id: String(i.id), item_name: i.name, quantity: i.qty };
    }),
  });

  const root = document.getElementById("app-root");
  const isLoggedIn = root.dataset.loggedIn === "true";

  if (isLoggedIn) {
      // Pleasant final step: confirm the saved delivery address (editable) before
      // placing. No decisions — just "deliver here?" + Confirm.
      openConfirmAddr();
      return;
  }

  // Show delivery details modal — customer fills name/phone/location first
  document.getElementById("checkout-overlay").classList.add("open");
  lockBodyScroll();
  // Pre-focus first field — desktop only. On a phone this opened the keyboard
  // over the form before the customer had seen what it asks for.
  if (!keyboardOnDemand()) {
    setTimeout(() => {
      const f = document.getElementById("co-name");
      if (f) f.focus();
    }, 120);
  }
}

// ── DELIVERY ZONE PICKER (logged-in checkout without a saved zone) ────────
function openZonePicker() {
  var ov = document.getElementById("zone-overlay");
  if (!ov) return false;
  ov.classList.add("open");
  lockBodyScroll();
  return true;
}

function closeZonePicker() {
  var ov = document.getElementById("zone-overlay");
  if (ov) ov.classList.remove("open");
  unlockBodyScroll();
}

async function selectZone(zoneId, btn) {
  var buttons = document.querySelectorAll(".zone-btn");
  buttons.forEach(function (b) { b.disabled = true; });
  if (btn) btn.classList.add("zone-btn--busy");

  var csrfEl = document.querySelector("[name=csrfmiddlewaretoken]");
  var token  = csrfEl ? csrfEl.value : ((document.cookie.match('(^|;) ?csrftoken=([^;]*)(;|$)') || [])[2] || "");

  try {
    var res  = await fetch("/api/set-zone/", {
      method:  "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": token },
      body:    JSON.stringify({ zone_id: zoneId }),
    });
    var data = await res.json();
    if (data.success) {
      document.getElementById("app-root").dataset.hasZone = "true";
      closeZonePicker();
      showToast("Delivery area saved ✓");
      // Continue the order the customer was placing
      submitOrderDirectly();
      return;
    }
    showToast(data.error || "Could not save your zone. Please try again.", "error");
  } catch (e) {
    showToast("Network error. Please try again.", "error");
  }
  buttons.forEach(function (b) { b.disabled = false; });
  if (btn) btn.classList.remove("zone-btn--busy");
}

window.openZonePicker  = openZonePicker;
window.closeZonePicker = closeZonePicker;
window.selectZone      = selectZone;

// ── Logged-in delivery confirmation popup ──────────────────────────────────
function openConfirmAddr() {
  var root  = document.getElementById("app-root");
  var addr  = (root.dataset.address || "").trim();
  var shown = document.getElementById("confirm-addr-shown");
  var input = document.getElementById("confirm-addr-input");
  var edit  = document.getElementById("confirm-addr-edit");
  var err   = document.getElementById("confirm-addr-error");
  if (err) err.style.display = "none";
  input.value = addr;
  if (addr) {
    shown.textContent = addr; shown.style.display = "";
    edit.style.display = ""; input.style.display = "none";
  } else {
    // No saved address yet — go straight to the editable field.
    shown.style.display = "none"; edit.style.display = "none"; input.style.display = "";
  }
  document.getElementById("confirm-addr-overlay").classList.add("open");
  if (typeof lockBodyScroll === "function") lockBodyScroll();
}
function closeConfirmAddr() {
  document.getElementById("confirm-addr-overlay").classList.remove("open");
  if (typeof unlockBodyScroll === "function") unlockBodyScroll();
}
function unlockConfirmAddr(e) {
  if (e) e.preventDefault();
  document.getElementById("confirm-addr-shown").style.display = "none";
  document.getElementById("confirm-addr-edit").style.display  = "none";
  var input = document.getElementById("confirm-addr-input");
  input.style.display = "";
  // Don't auto-open the keyboard on phones (the same jump we fixed elsewhere).
  if (!(typeof keyboardOnDemand === "function" && keyboardOnDemand())) input.focus();
}
function confirmAddressAndOrder() {
  var input = document.getElementById("confirm-addr-input");
  var shown = document.getElementById("confirm-addr-shown");
  var err   = document.getElementById("confirm-addr-error");
  var editing = input.style.display !== "none";
  var addr = (editing ? input.value : shown.textContent || "").trim();
  if (!addr) {   // only stop on an empty box; real addresses vary in length
    if (err) { err.textContent = "Please enter your delivery address."; err.style.display = "block"; }
    unlockConfirmAddr();
    return;
  }
  var btn = document.getElementById("confirm-addr-btn");
  if (btn) { btn.disabled = true; btn.textContent = "Placing order…"; }
  closeConfirmAddr();
  // Only send an override when they actually changed it, so we don't rewrite
  // the saved address on every order.
  var saved = (document.getElementById("app-root").dataset.address || "").trim();
  submitOrderDirectly(addr !== saved ? addr : (saved ? undefined : addr))
    .finally(function () { if (btn) { btn.disabled = false; btn.textContent = "Confirm order"; } });
}
window.openConfirmAddr = openConfirmAddr;
window.closeConfirmAddr = closeConfirmAddr;
window.unlockConfirmAddr = unlockConfirmAddr;
window.confirmAddressAndOrder = confirmAddressAndOrder;

async function submitOrderDirectly(addressOverride) {
  const btn = document.querySelector(".cart-checkout-btn");
  const origText = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = "Processing...";

  const productSubtotal = cart.reduce((sum, item) => {
    return sum + (parseInt((item.price_main || "0").replace(/\D/g, "")) || 0) * item.qty;
  }, 0);
  const extrasSubtotal  = extrasData.reduce((sum, e) => sum + e.price, 0);
  const subtotal        = productSubtotal + extrasSubtotal;
  const discount        = (window._promoData && window._promoData.discount_amount) ? window._promoData.discount_amount : 0;
  const cartTotal       = Math.max(0, subtotal - discount);

  try {
    const csrfEl = document.querySelector("[name=csrfmiddlewaretoken]");
    let csrfToken = csrfEl ? csrfEl.value : "";
    if (!csrfToken) {
       const m = document.cookie.match('(^|;) ?csrftoken=([^;]*)(;|$)');
       csrfToken = m ? m[2] : '';
    }

    const orderPayload = {
      items: cart,
      extras: extrasData,
      total: cartTotal,
    };
    if (addressOverride) orderPayload.delivery_address = addressOverride;
    if (window._promoData) {
      orderPayload.promo_id        = window._promoData.promo_id;
      orderPayload.discount_amount = window._promoData.discount_amount;
    }

    const res = await fetch("/api/order/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify(orderPayload),
    });

    const resData = await res.json();
    if (resData.error) {
       showToast(resData.error, "error");
       btn.disabled = false;
       btn.innerHTML = origText;
       return;
    }

    clearCart();
    cart = [];
    updateCartUI();

    // Both flows land on the order page. Confirmation used to be rendered
    // inside the cart drawer, which is why this branched — that panel is gone.
    track("purchase", {
      transaction_id: resData.order_code || "",
      currency: "NPR",
      value: cartTotal,
    });

    showToast("Order placed successfully!", "premium");
    toggleCart(false);
    // ?new=1 so the order page plays the success tick — this logged-in path
    // (submitOrderDirectly) was missing it, so PC/logged-in orders showed no
    // confirmation animation at all.
    window.location.href = resData.order_code
      ? "/orders/" + encodeURIComponent(resData.order_code) + "/?new=1"
      : "/dashboard/";
  } catch (_) {
    showToast("Network error. Could not place order.", "error");
    btn.disabled = false;
    btn.innerHTML = origText;
  }
}

function handleCheckoutOverlayClick(e) {
  if (e.target.id === "checkout-overlay") closeCheckoutModal();
}

function closeCheckoutModal() {
  const ov = document.getElementById("checkout-overlay");
  if (!ov || !ov.classList.contains("open")) return;   // never unlock twice
  ov.classList.remove("open");
  unlockBodyScroll();
  // Clear validation error if any
  const err = document.getElementById("checkout-error");
  if (err) { err.style.display = "none"; err.textContent = ""; }
}

async function submitOrder(e) {
  e.preventDefault();

  const name    = (document.getElementById("co-name").value || "").trim();
  const phone   = (document.getElementById("co-phone").value || "").trim();
  const address = (document.getElementById("co-address").value || "").trim();
  const errEl   = document.getElementById("checkout-error");
  const btn     = document.getElementById("checkout-submit-btn");

  // Client-side validation
  if (!name || !phone || !address) {
    errEl.textContent = "Please fill in all fields before continuing.";
    errEl.style.display = "block";
    return;
  }
  if (!validatePhone(phone, errEl, (document.getElementById("co-country-code")||{}).value)) return;
  errEl.style.display = "none";

  // Recompute from source of truth — never trust a previously displayed value
  const productSubtotal = cart.reduce((sum, item) => {
    return sum + (parseInt((item.price_main || "0").replace(/\D/g, "")) || 0) * item.qty;
  }, 0);
  const extrasSubtotal  = extrasData.reduce((sum, e) => sum + e.price, 0);
  const subtotal        = productSubtotal + extrasSubtotal;
  const discount        = (window._promoData && window._promoData.discount_amount) ? window._promoData.discount_amount : 0;
  const cartTotal       = Math.max(0, subtotal - discount);

  // Disable button to prevent double-submit
  const _checkoutBtnLabel = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = "Saving…";

  // Save order to DB — capture order_code and whether this phone can be claimed
  let orderCode = "";
  let _claimable = false;
  try {
    const csrfEl = document.querySelector("[name=csrfmiddlewaretoken]");
    const csrfToken = csrfEl ? csrfEl.value : "";
    const ccEl = document.getElementById("co-country-code");
    const orderPayload = {
      name, phone, address,
      country_code: ccEl ? ccEl.value : "+977",
      items: cart,
      extras: extrasData,
      total: cartTotal,
    };
    if (window._promoData) {
      orderPayload.promo_id        = window._promoData.promo_id;
      orderPayload.discount_amount = window._promoData.discount_amount;
    }
    const res = await fetch("/api/order/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify(orderPayload),
    });
    const resData = await res.json();
    if (res.status === 409 && resData.needs_login) {
      // Returning customer. Sign them in RIGHT HERE — no navigation, so the
      // cart in localStorage survives — then place the order for real.
      const box = document.getElementById("checkout-signin");
      if (box) {
        box.style.display = "block";
        // Server already resolved the account key; send it back as-is with a
        // +977 code so phone_to_username() is a no-op and cannot re-prefix it.
        window._pendingLoginPhone = resData.phone || phone;
        window._pendingLoginCC = "+977";
        const pw = document.getElementById("signin-password");
        if (pw && !keyboardOnDemand()) pw.focus();
      }
      errEl.style.display = "none";
      btn.disabled = false;
      btn.innerHTML = _checkoutBtnLabel;
      return;
    }
    if (!res.ok || !resData.success) {
      // The server REJECTED this order (bad name/address, empty cart, rate
      // limit). Previously the code ignored the response and opened WhatsApp
      // anyway, so the customer saw "Order sent!" for an order that was never
      // saved. Stop here and show them what to fix.
      errEl.textContent = resData.error || "We couldn't place that order. Please check your details.";
      errEl.style.display = "block";
      btn.disabled = false;
      btn.innerHTML = _checkoutBtnLabel;
      return;
    }
    orderCode = resData.order_code || "";
    _claimable = !!resData.can_claim;
  } catch (_) {
    errEl.textContent = "Network error. Please check your connection and try again.";
    errEl.style.display = "block";
    btn.disabled = false;
    btn.innerHTML = _checkoutBtnLabel;
    return;
  }

  // Order is SAVED. Show the confirmation in-app instead of handing the
  // customer off to WhatsApp — they get a code they can track, and the shop
  // gets an order-notification email. WhatsApp stays as a secondary way to
  // ask about this specific order.
  cart = [];
  clearCart();
  updateCartUI();
  closeCheckoutModal();
  document.getElementById("checkout-form").reset();
  btn.disabled = false;
  btn.innerHTML = _checkoutBtnLabel;

  track("purchase", {
    transaction_id: orderCode,
    currency: "NPR",
    value: cartTotal,
  });

  toggleCart(false);
  // A dedicated page, not a success state inside the cart drawer. The drawer
  // version also left every footer child hidden, so the Confirm Order button
  // never came back and a guest could not place a second order.
  window.location.href = "/orders/" + encodeURIComponent(orderCode) + "/?new=1";
}

async function claimAccount() {
  const pwEl  = document.getElementById("claim-password");
  const errEl = document.getElementById("claim-error");
  const btn   = document.getElementById("claim-btn");
  if (!pwEl || !errEl || !btn) return;
  const pw = pwEl.value || "";

  if (pw.length < 8 || !/\d/.test(pw)) {
    errEl.textContent = "Password must be at least 8 characters and include a number.";
    errEl.style.display = "block";
    return;
  }
  errEl.style.display = "none";
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Creating…";

  // ONLY the network call is guarded. A bug in the code that runs afterwards
  // used to fall into this same catch and report "Network error" for an
  // account that had in fact been created — the customer was told it failed,
  // then told it already existed when they retried.
  let res, data;
  try {
    const csrfEl = document.querySelector("[name=csrfmiddlewaretoken]");
    res = await fetch("/api/claim-account/", {
      method: "POST",
      headers: { "Content-Type": "application/json",
                 "X-CSRFToken": csrfEl ? csrfEl.value : "" },
      body: JSON.stringify({
        order_code: window._claimOrderCode,
        password: pw,
        name: (document.getElementById("claim-name") || {}).value || "",
      }),
    });
    data = await res.json().catch(function () { return {}; });
  } catch (_) {
    errEl.textContent = "Network error. Please check your connection and try again.";
    errEl.style.display = "block";
    btn.disabled = false;
    btn.textContent = label;
    return;
  }

  if (!res.ok || !data.success) {
    errEl.textContent = data.error || "Could not create the account. Please try again.";
    errEl.style.display = "block";
    btn.disabled = false;
    btn.textContent = label;
    return;
  }

  // Created and signed in. Show the credentials ONCE — this is the only
  // moment the password can be displayed, since the server stores a hash.
  btn.textContent = "Account created ✓";
  const ov = document.getElementById("creds-overlay");
  const cu = document.getElementById("creds-user");
  const cp = document.getElementById("creds-pass");
  if (ov && cu && cp) {
    const shown = document.getElementById("claim-user-shown");
    cu.textContent = shown ? (shown.textContent || "").trim() : "";
    cp.textContent = pw;
    ov.classList.add("open");
    lockBodyScroll();
  } else {
    // Modal missing for any reason — never strand them on a dead screen.
    window.location.href = (data.redirect || "/dashboard/");
  }
}

function closeCreds() {
  const ov = document.getElementById("creds-overlay");
  if (!ov || !ov.classList.contains("open")) return;
  ov.classList.remove("open");
  unlockBodyScroll();
  // The claim card is done with — replace it with a quiet confirmation so the
  // page does not still invite them to create the account they just created.
  const card = document.querySelector(".claim-page");
  if (card) card.innerHTML =
    '<div class="claim-card claim-card--done">✅ Signed in. ' +
    '<a href="/dashboard/">Your dashboard →</a></div>';
}


// Sign a returning customer in from inside the checkout modal, then place the
// order they were already trying to place. Never navigates, so the cart is
// never lost.
async function checkoutSignIn() {
  const pw    = (document.getElementById("signin-password").value || "");
  const errEl = document.getElementById("signin-error");
  const btn   = document.getElementById("signin-btn");
  if (!errEl || !btn) return;
  if (!pw) {
    errEl.textContent = "Enter your password to continue.";
    errEl.style.display = "block";
    return;
  }
  errEl.style.display = "none";
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Signing in…";
  try {
    const csrfEl = document.querySelector("[name=csrfmiddlewaretoken]");
    const res = await fetch("/api/checkout-login/", {
      method: "POST",
      headers: { "Content-Type": "application/json",
                 "X-CSRFToken": csrfEl ? csrfEl.value : "" },
      body: JSON.stringify({ phone: window._pendingLoginPhone,
                             country_code: window._pendingLoginCC || "+977",
                             password: pw }),
    });
    const data = await res.json();
    if (!res.ok || !data.success) {
      errEl.textContent = data.error || "Could not sign you in.";
      errEl.style.display = "block";
      btn.disabled = false; btn.textContent = label;
      return;
    }
    // Now authenticated. The order API takes name/phone/address from the
    // PROFILE for logged-in users, and refuses without a delivery zone — so
    // collect that first rather than letting the order fail after login.
    // Refresh every CSRF input: login() rotated the token, so the order POST
    // that follows would 403 with the stale one.
    if (data.csrf_token) {
      document.querySelectorAll("[name=csrfmiddlewaretoken]").forEach(function (el) {
        el.value = data.csrf_token;
      });
    }
    const root = document.getElementById("app-root");
    if (root) { root.dataset.loggedIn = "true"; if (data.has_zone) root.dataset.hasZone = "true"; }
    document.getElementById("checkout-signin").style.display = "none";
    btn.disabled = false; btn.textContent = label;

    if (!data.has_zone && typeof openZonePicker === "function") {
      closeCheckoutModal();
      if (openZonePicker()) return;
    }
    closeCheckoutModal();
    await submitOrderDirectly();
  } catch (_) {
    errEl.textContent = "Network error. Please try again.";
    errEl.style.display = "block";
    btn.disabled = false; btn.textContent = label;
  }
}




// ── PRICING EXTRAS ────────────────────────────────────────────────────────

function loadExtras() {
  extrasData = window.PRICING_EXTRAS || [];
}

// ── BILL BREAKDOWN TOGGLE ─────────────────────────────────────────────────
let _billOpen = false;

function toggleBillBreakdown() {
  _billOpen = !_billOpen;
  const breakdown  = document.getElementById("cart-price-breakdown");
  const label      = document.getElementById("cart-bill-toggle-label");
  const arrow      = document.getElementById("cart-bill-arrow");
  if (!breakdown) return;
  breakdown.style.display = _billOpen ? "block" : "none";
  // Label stays put now that the button only owns half a row: swapping
  // View/Hide resized the button mid-tap and there is no width to spare.
  // The arrow carries the open/closed state on its own.
  if (label) label.textContent = "Est. Bill";
  if (arrow) arrow.textContent = _billOpen ? "▴" : "▾";
}

window.toggleBillBreakdown = toggleBillBreakdown;

// ── PRODUCT FILTERING ─────────────────────────────────────────────────────
let productCache = {};
let _filterAbort = null;

async function filterProducts(cat, btn) {
  document.querySelectorAll(".filter-tab").forEach(t => t.classList.remove("active"));
  btn.classList.add("active");
  const grid = document.getElementById("productsGrid");
  grid.style.opacity = "0.4";

  if (!productCache[cat]) {
    // Cancel any in-flight request from a previous rapid click
    if (_filterAbort) { _filterAbort.abort(); }
    _filterAbort = new AbortController();
    try {
      const res = await fetch(`/api/products/?category=${cat}`, { signal: _filterAbort.signal });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      productCache[cat] = data.products;
    } catch(e) {
      if (e.name === "AbortError") return; // superseded by a newer click — do nothing
      showToast("Couldn't load products. Please try again.", "error");
      grid.style.opacity = "1";
      return;
    }
  }

  if (productCache[cat]) {
    renderProducts(productCache[cat]); // renderProducts resets _allExpanded internally
    // Non-"all" categories expand fully so user sees everything in that category
    if (cat !== "all") _allExpanded = true;
    _applyPageLimit();
    applyViewMode();
  }
  grid.style.opacity = "1";
  observeFadeIns();
}

function filterProductsBySearch() {
  const query      = document.getElementById("productSearch").value.toLowerCase().trim();
  const activeTab  = document.querySelector(".filter-tab.active");
  const catSlug    = (activeTab && activeTab.dataset.slug) ? activeTab.dataset.slug : "all";
  const cards      = Array.from(document.querySelectorAll("#productsGrid .product-card"));
  const isSearching = query.length > 0;

  // When searching: show ALL matches (bypass pagination).
  // When not searching: re-apply pagination limit.
  let visibleCount = 0;
  cards.forEach(card => {
    const name     = card.dataset.name || "";
    const category = card.dataset.category || "";
    const matchesQuery = !isSearching || name.includes(query);
    const matchesCat   = (catSlug === "all" || category === catSlug);
    const match        = matchesQuery && matchesCat;
    card.dataset.searchHidden = match ? "0" : "1";
    if (match) visibleCount++;
  });

  if (isSearching) {
    // Show all search-matched cards, ignore pagination
    cards.forEach(card => {
      if (card.dataset.searchHidden === "0") {
        card.style.display   = "";
        card.dataset.lmHidden = "0";
      } else {
        card.style.display = "none";
      }
    });
    document.getElementById("loadMoreWrap") && (document.getElementById("loadMoreWrap").style.display = "none");
  } else {
    // No search active — reset to show/collapse state
    cards.forEach(card => { card.dataset.searchHidden = "0"; });
    _allExpanded = false;
    _applyPageLimit();
  }

  // Empty state
  const grid = document.getElementById("productsGrid");
  const prev = grid.querySelector(".search-empty");
  if (prev) prev.remove();
  if (visibleCount === 0 && cards.length > 0) {
    const el       = document.createElement("div");
    el.className   = "search-empty";
    el.style.gridColumn = "1/-1";
    el.innerHTML   = `<p class="search-empty-emoji">🍃</p><p class="search-empty-title">Not in season just yet</p><p class="search-empty-sub">We don't have that one right now — but our shelves change daily. Try something else or check back soon.</p>`;
    grid.appendChild(el);
  }
}

function renderProducts(products) {
  _allExpanded = false; // reset on every category render
  const grid = document.getElementById("productsGrid");
  if (!products.length) {
    grid.innerHTML = `<div class="search-empty" style="grid-column:1/-1"><p class="search-empty-emoji">🍃</p><p class="search-empty-title">Not in season just yet</p><p class="search-empty-sub">We don't have that one right now — but our shelves change daily. Try something else or check back soon.</p></div>`;
    const wrap = document.getElementById("loadMoreWrap");
    if (wrap) wrap.style.display = "none";
    return;
  }
  grid.innerHTML = products.map(p => {
    const cartItem = cart.find(c => c.id === p.id);
    const cartQty = cartItem ? cartItem.qty : 0;
    // Use category_slug (not name) so data-category matches filter tab data-slug
    const catSlug = p.category_slug || "all";

    return `
      <div class="product-card fade-in ${!p.is_available ? 'out-of-stock' : ''}" data-name="${escapeHTML(p.name).toLowerCase()}" data-category="${escapeHTML(catSlug)}">
        <a href="/products/${escapeHTML(p.slug)}/" class="product-card-img-link">
          <div class="product-img">
            ${p.image_url ? `<img src="${escapeHTML(p.image_url)}" class="product-photo" loading="lazy" decoding="async"/>` : `<span class="product-emoji-span">${escapeHTML(p.emoji)}</span>`}
            ${p.on_sale ? `<div class="product-badge" style="--badge-bg:${escapeHTML(p.sale_color||'#d02b2b')};--badge-fg:${escapeHTML(p.sale_fg||'#fff')}">${escapeHTML(p.sale_label)}</div>` : (p.badge_label ? `<div class="product-badge" style="--badge-bg:${escapeHTML(p.badge_color||'#d2691e')};--badge-fg:${escapeHTML(p.badge_fg||'#fff')}">${p.badge_icon ? escapeHTML(p.badge_icon)+' ' : ''}${escapeHTML(p.badge_label)}</div>` : "")}
          </div>
        </a>
        <div class="product-body">
          ${p.category ? `<div class="product-category"${p.category_color ? ` style="--pill-bg:${escapeHTML(p.category_color)};--pill-fg:${escapeHTML(p.category_fg||'#fff')}"` : ""}>${p.category_icon ? `<span class="pill-icon">${escapeHTML(p.category_icon)}</span>` : ""}${escapeHTML(p.category)}</div>` : ""}
          <div class="product-name"><a href="/products/${escapeHTML(p.slug)}/" class="product-name-link">${escapeHTML(p.name)}</a></div>
          <div class="product-desc">${escapeHTML(p.desc)}</div>
          <div class="product-footer">
            ${p.is_available ? `
              <div class="product-price">${p.on_sale ? `<span class="price-was">Rs. ${p.original_price}</span> ` : ""}${escapeHTML(p.price_main)} <span>/ ${escapeHTML(p.price_unit)}</span></div>
              <button type="button" class="btn-add-cart"
                  data-id="${p.id}" data-name="${escapeHTML(p.name)}" data-emoji="${escapeHTML(p.emoji)}"
                  data-image-url="${escapeHTML(p.image_url || '')}" data-price="${escapeHTML(p.price)}"
                  data-price-main="${escapeHTML(p.price_main)}" data-price-unit="${escapeHTML(p.price_unit)}">
                  Add to Cart
                </button>
            ` : `<div class="out-of-stock-label">Out of Stock</div>`}
          </div>
        </div>
      </div>
    `;
  }).join("");
  // Apply show/collapse limit now that new cards are in the DOM
  _applyPageLimit();
}

// ── FADE IN OBSERVER ──────────────────────────────────────────────────────
function observeFadeIns() {
  const io = new IntersectionObserver(entries => {
    const toReveal = [];
    entries.forEach(e => { if (e.isIntersecting) { toReveal.push(e.target); io.unobserve(e.target); } });
    // Batch classList changes at frame start — prevents style recalc mid-scroll composite
    if (toReveal.length) requestAnimationFrame(() => toReveal.forEach(el => el.classList.add("visible")));
  }, { threshold: 0.1 });
  document.querySelectorAll(".fade-in:not(.visible)").forEach(el => io.observe(el));
}

// ── PHONE VALIDATION HELPERS ──────────────────────────────────────────────
function digitsOnly(val) { return val.replace(/\D/g, ""); }

function attachPhoneCounter(inputId) {
  const inp = document.getElementById(inputId);
  if (!inp) return;
  const counter = document.createElement("span");
  counter.className = "phone-counter";
  counter.textContent = "0 / 10 digits";
  inp.insertAdjacentElement("afterend", counter);

  inp.addEventListener("input", () => {
    inp.value = digitsOnly(inp.value);
    const n = inp.value.length;
    counter.textContent = `${n} / 10 digits`;
    counter.classList.toggle("phone-counter-ok", n === 10);
    counter.classList.toggle("phone-counter-bad", n > 0 && n !== 10);
  });
}

function validatePhone(phone, errEl, countryCode) {
  // Nepal: 8-10 digits. Mobiles are 10 (98XXXXXXXX) but landlines are shorter,
  // and insisting on 10 turned away anyone who only has one. Customers abroad
  // sending gifts home have their own lengths entirely (UAE 9, UK 10-11).
  const digits = digitsOnly(phone);
  const cc = digitsOnly(countryCode || "+977") || "977";
  if (cc === "977") {
    if (digits.length < 8 || digits.length > 10) {
      if (errEl) { errEl.textContent = "Please enter a valid phone number (8-10 digits)."; errEl.style.display = "block"; }
      return false;
    }
    return true;
  }
  if (digits.length < 6 || digits.length > 15) {
    if (errEl) { errEl.textContent = "Please enter a valid phone number."; errEl.style.display = "block"; }
    return false;
  }
  return true;
}

// ── JIBBERISH DETECTION ───────────────────────────────────────────────────
function jibberishError(text) {
  const t = text.trim();
  if (t.length < 15) return "Please write at least a brief message (15+ characters).";
  const words = t.split(/\s+/).filter(w => w.length > 0);
  if (words.length < 3) return "Please write at least 3 words.";
  if (/(.)\1{4,}/.test(t)) return "Please write a genuine message.";
  if (/qwert|asdfg|zxcvb|jkl;|uiop|ghjkl/i.test(t)) return "Please write a genuine message.";
  const unique = new Set(t.toLowerCase().replace(/\s/g, "")).size;
  if (unique < 5) return "Please write a genuine message.";
  return null;
}

// ── VIEW MODE TOGGLE ──────────────────────────────────────────────────────
let viewMode = "double";
try { viewMode = localStorage.getItem("falfruit_view") || "double"; } catch(_) {}

function applyViewMode() {
  const grid = document.getElementById("productsGrid");
  const btn  = document.getElementById("viewToggleBtn");
  if (!grid || !btn) return;
  const isList = viewMode === "list";
  // Explicitly add/remove both classes so no stale state can linger
  grid.classList.remove("view-list", "view-double");
  grid.classList.add(isList ? "view-list" : "view-double");
  // Swap icon via explicit class
  if (isList) {
    btn.classList.add("is-list");
  } else {
    btn.classList.remove("is-list");
  }
}

function toggleViewMode() {
  viewMode = viewMode === "double" ? "list" : "double";
  applyViewMode();
  try { localStorage.setItem("falfruit_view", viewMode); } catch(_) {}
}

// ── SHOW ALL / COLLAPSE ───────────────────────────────────────────────────
// Shows PAGE_SIZE cards initially.
// One button: "Show All X Products" → reveals all → becomes "Collapse".

const PAGE_SIZE  = 12;
let _allExpanded = false;   // true = all cards shown

function _getPaginableCards() {
  // Cards not hidden by search
  return Array.from(document.querySelectorAll("#productsGrid .product-card"))
    .filter(c => c.dataset.searchHidden !== "1");
}

function _applyPageLimit() {
  const cards = _getPaginableCards();
  const total = cards.length;
  const wrap  = document.getElementById("loadMoreWrap");
  const btn   = document.getElementById("loadMoreBtn");
  const lbl   = document.getElementById("loadMoreLabel");

  if (total <= PAGE_SIZE) {
    // All cards fit — no button needed
    cards.forEach(c => { c.style.display = ""; c.dataset.lmHidden = "0"; });
    if (wrap) wrap.style.display = "none";
    return;
  }

  if (_allExpanded) {
    cards.forEach(c => { c.style.display = ""; c.dataset.lmHidden = "0"; });
    if (wrap) wrap.style.display = "block";
    if (btn)  btn.dataset.mode = "collapse";
    if (lbl)  lbl.textContent  = "Collapse";
  } else {
    cards.forEach((c, i) => {
      const hide = i >= PAGE_SIZE;
      c.style.display    = hide ? "none" : "";
      c.dataset.lmHidden = hide ? "1" : "0";
    });
    if (wrap) wrap.style.display = "block";
    if (btn)  btn.dataset.mode = "expand";
    if (lbl)  lbl.textContent  = "Show All Products";
  }
}

function toggleShowAll() {
  const btn  = document.getElementById("loadMoreBtn");
  const mode = btn ? btn.dataset.mode : "expand";
  _allExpanded = (mode === "expand");
  _applyPageLimit();
  if (_allExpanded) {
    observeFadeIns();
  } else {
    // Collapsed — scroll up to products section smoothly
    const sec = document.getElementById("products");
    if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

window.toggleShowAll = toggleShowAll;

// Called by renderProducts (AJAX category switch) to reset state
function _resetPageLimit() {
  _allExpanded = false;
  _applyPageLimit();
}

// ── INIT ──────────────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  updateCartUI();
  _allExpanded = false;
  _applyPageLimit();
  observeFadeIns();
  attachPhoneCounter("co-phone");
  attachPhoneCounter("fb-phone");
  applyViewMode();
  loadExtras();
});

// ── CART DISCLAIMER ───────────────────────────────────────────────────────
(function () {
  var STORAGE_KEY = 'falfruit_disclaimer_hidden';

  function initDisclaimer() {
    var disclaimer = document.getElementById('cart-disclaimer');
    var hideBtn    = document.getElementById('cart-disclaimer-hide');
    if (!disclaimer || !hideBtn) return;

    // Already hidden — suppress instantly, no animation flash
    if (localStorage.getItem(STORAGE_KEY) === 'true') {
      disclaimer.style.transition = 'none';
      disclaimer.classList.add('hidden');
      return;
    }

    hideBtn.addEventListener('click', function () {
      disclaimer.classList.add('hidden');
      localStorage.setItem(STORAGE_KEY, 'true');
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initDisclaimer);
  } else {
    initDisclaimer();
  }
})();


// ── EXPORTS ───────────────────────────────────────────────────────────────
window.updateCartUI = updateCartUI;
window.lockBodyScroll = lockBodyScroll;
window.unlockBodyScroll = unlockBodyScroll;
window.toggleMenu = toggleMenu;
window.toggleCart = toggleCart;
window.closeCart = closeCart;
window.updateProductQty = updateProductQty;
window.addToCartFromBtn = addToCartFromBtn;
window.addToCartFromEl = addToCartFromEl;
window.updateCartItemQty = updateCartItemQty;
window.removeCartItem = removeCartItem;
window.startCheckout    = startCheckout;
// Alias: a cached page may still have onclick="checkoutWhatsApp()".
window.checkoutWhatsApp = startCheckout;
window.handleCheckoutOverlayClick = handleCheckoutOverlayClick;
window.closeCheckoutModal = closeCheckoutModal;
window.submitOrder = submitOrder;
window.claimAccount = claimAccount;
window.closeCreds   = closeCreds;
window.checkoutSignIn = checkoutSignIn;
window.filterProducts = filterProducts;
window.toggleViewMode = toggleViewMode;
window.filterProductsBySearch = debounce(filterProductsBySearch, 250);
window.toggleWaPopup = () => document.getElementById('wa-popup').classList.toggle('show');

// ── FEEDBACK MODAL ────────────────────────────────────────────────────────
let fbStarValue = 5;

function openFeedbackModal() {
  fbStarValue = 5;
  const modal = document.getElementById("feedback-modal");
  if (!modal) return;
  ["fb-name","fb-phone","fb-message"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = "";
  });
  setFeedbackStar(5);
  const msg = document.getElementById("fb-msg");
  if (msg) { msg.textContent = ""; msg.className = ""; }
  modal.style.display = "flex";
  lockBodyScroll();
}

function closeFeedbackModal() {
  const modal = document.getElementById("feedback-modal");
  if (modal) modal.style.display = "none";
  unlockBodyScroll();
}

function setFeedbackStar(val) {
  fbStarValue = val;
  document.querySelectorAll("#fb-stars .fb-star").forEach((btn, i) => {
    btn.classList.toggle("active", i < val);
  });
}

async function submitFeedback() {
  const name    = (document.getElementById("fb-name")?.value || "").trim();
  const phone   = (document.getElementById("fb-phone")?.value || "").trim();
  const message = (document.getElementById("fb-message")?.value || "").trim();
  const msg     = document.getElementById("fb-msg");

  if (!name || !phone || !message) {
    if (msg) { msg.textContent = "Please fill in all fields."; msg.className = "fb-msg-error"; }
    return;
  }
  if (digitsOnly(phone).length !== 10) {
    if (msg) { msg.textContent = "Phone number must be exactly 10 digits."; msg.className = "fb-msg-error"; }
    return;
  }
  const jibErr = jibberishError(message);
  if (jibErr) {
    if (msg) { msg.textContent = jibErr; msg.className = "fb-msg-error"; }
    return;
  }

  const btn = document.getElementById("fb-submit-btn");
  if (btn) { btn.disabled = true; btn.textContent = "Sending…"; }

  try {
    const res = await fetch("/api/feedback/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": getCsrfToken() },
      body: JSON.stringify({ name, phone, stars: fbStarValue, message }),
    });
    const data = await res.json();
    if (data.success) {
      if (msg) { msg.textContent = "Thank you! Your feedback has been received."; msg.className = "fb-msg-success"; }
      ["fb-name","fb-phone","fb-message"].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = "";
      });
      setTimeout(closeFeedbackModal, 2200);
    } else {
      if (msg) { msg.textContent = data.error || "Something went wrong."; msg.className = "fb-msg-error"; }
    }
  } catch {
    if (msg) { msg.textContent = "Network error. Please try again."; msg.className = "fb-msg-error"; }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Submit Feedback"; }
  }
}

function getCsrfToken() {
  const cookie = document.cookie.split(";").find(c => c.trim().startsWith("csrftoken="));
  return cookie ? cookie.split("=")[1].trim() : "";
}

window.openFeedbackModal  = openFeedbackModal;
window.closeFeedbackModal = closeFeedbackModal;
window.setFeedbackStar    = setFeedbackStar;
window.submitFeedback     = submitFeedback;

// ── Hero exact height + F11 detection ───────────────────────────────────────
(function() {
  var hero = document.getElementById('hero');
  var subHeroes = document.querySelectorAll('.page-hero--info, .page-hero--contact');
  // Track the width the last size was computed against. Mobile browsers
  // (Samsung Internet, Chrome mobile, iOS Safari) fire "resize" every time
  // the URL bar hides on scroll-up or reappears on scroll-down — but the
  // width is unchanged. Recomputing the hero pixel height on every one of
  // those fires made background-size:cover re-crop the image, which looked
  // like the hero was zooming in and out as you scrolled. Track width and
  // ignore height-only "resizes".
  var lastWidth = window.innerWidth;
  function applySize() {
    var h = window.innerHeight;
    var zoom = parseFloat(getComputedStyle(document.body).zoom) || 1;
    // Phones: 82% of the viewport, so the marquee and the top of the product
    // grid PEEK above the fold. A full-screen hero showed zero product and
    // GA4 recorded near-total homepage bounce — visitors had no idea there
    // was anything below. Visible cut-off content is a stronger scroll cue
    // than any arrow (the arrow is added too). Desktop keeps the full hero.
    var heroRatio = window.innerWidth <= 768 ? 0.82 : 1;
    if (hero) hero.style.height = (h * heroRatio / zoom) + 'px';
    // Sub-page heroes: same height on both pages (50% of viewport, zoom-corrected)
    var subRatio = window.innerWidth <= 768 ? 0.45 : 0.36;
    var subH = (h * subRatio) / zoom;
    subHeroes.forEach(function(el) { el.style.height = subH + 'px'; });
  }
  function updateFullscreenClass() {
    // F11 fires fullscreenchange in Chrome and Firefox, so the Fullscreen
    // API catches both real fullscreen and F11. The old height-based
    // heuristic misfired constantly and hid the homepage marquee.
    var isFull = !!(document.fullscreenElement || document.webkitFullscreenElement);
    document.body.classList.toggle('f11-mode', isFull);
  }
  applySize();
  updateFullscreenClass();
  window.addEventListener('resize', function() {
    if (window.innerWidth !== lastWidth) {
      lastWidth = window.innerWidth;
      applySize();
    }
    // fullscreen check is cheap and safe on every resize
    updateFullscreenClass();
  });
  window.addEventListener('orientationchange', function() {
    lastWidth = window.innerWidth;
    applySize();
  });
  document.addEventListener('fullscreenchange', updateFullscreenClass);
  document.addEventListener('webkitfullscreenchange', updateFullscreenClass);
})();

})();

// ── ON-SCREEN KEYBOARD ────────────────────────────────────────────────────
// Deliberately minimal. An earlier version resized overlays to the visual
// viewport and restyled the checkout modal into a sheet while the keyboard
// was open; on iOS that produced a full-width panel stuck over the page with
// no backdrop, and it did not always clear when the keyboard closed. Removed.
// All that remains: if a focused field is genuinely hidden behind the
// keyboard, nudge it into view by the smallest possible amount. When the
// field is already visible this does nothing, so iOS keeps its native
// behaviour untouched.
(function () {
  // iOS: DO NOTHING. Safari already scrolls a focused field into view, and it
  // does it better than we can. Worse, body carries zoom:0.9, and on WebKit
  // getBoundingClientRect() (zoomed px) and visualViewport.height (real px)
  // are not comparable — so this check judged VISIBLE fields as hidden and
  // yanked the page on every tap. That was the "messy, laggy, jumps on every
  // field" report from real iPhones. Tap, type, dismiss: all native.
  const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
             || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (isIOS) return;

  // Android only: position:fixed on the body (our modal scroll-lock) blocks
  // Chrome's native bring-into-view, so nudge — but only when the field is
  // genuinely hidden, and by the smallest amount, with no animation.
  document.addEventListener("focusin", function (e) {
    const el = e.target;
    if (!el || !el.matches || !el.matches("input, textarea, select")) return;
    setTimeout(function () {
      const vv = window.visualViewport;
      const visibleBottom = vv ? vv.height : window.innerHeight;
      const r = el.getBoundingClientRect();
      if (r.top >= 0 && r.bottom <= visibleBottom - 8) return;   // already fine
      try { el.scrollIntoView({ block: "nearest", behavior: "auto" }); }
      catch (_) { el.scrollIntoView(false); }
    }, 250);
  });
})();
