// Small extras; every page also works without this file.
"use strict";
document.documentElement.classList.add("js");
// iOS only shows :active (how everything looks under your finger, style.css) if somebody listens.
document.addEventListener("touchstart", function () {}, { passive: true });
// Which release this page came from (/assets/<version>/app.js). The server refuses a page to swap
// in for any other one (409), so it's loaded in full: new HTML never ends up with old styling.
var VERSION = (document.currentScript.src.match(/\/assets\/([^/]+)\//) || [])[1] || "";
var EASE = "cubic-bezier(.32,.72,0,1)", T = 220; // as --ease and --t in style.css

// ------------------------------------------------------------ per-page wiring (re-run after a swap)
function init(root) {
  if (root === document) openTarget();
  root.querySelectorAll("[data-copy]").forEach(function (btn) {
    if (!navigator.clipboard) return;
    btn.hidden = false;
    btn.addEventListener("click", function () {
      var el = document.getElementById(btn.dataset.copy);
      navigator.clipboard.writeText(el.value !== undefined ? el.value : el.textContent).then(function () {
        btn.textContent = "Gekopieerd ✓";
      });
    });
  });
  // Theme button: light (moon) -> dark (sun) -> roze (heart) -> light. Flips instantly and
  // remembers it in a cookie the server also reads.
  var NEXT = { light: "dark", dark: "roze", roze: "light" };
  var LABEL = { light: "Donker thema", dark: "Roze thema", roze: "Licht thema" };
  // The browser's address bar follows the header colour of the theme.
  function syncThemeColor() {
    var meta = document.querySelector('meta[name="theme-color"]');
    var header = document.querySelector("header.top");
    if (meta && header) meta.content = getComputedStyle(header).backgroundColor;
  }
  root.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.preventDefault();
      var html = document.documentElement;
      var secure = location.protocol === "https:" ? "; secure" : "";
      var next = NEXT[html.dataset.theme] || "dark";
      // Cross-fade to the new colours where the browser can (Chrome, Safari 18+).
      if (document.startViewTransition && !reducedMotion()) {
        document.startViewTransition(function () { html.dataset.theme = next; syncThemeColor(); });
      } else {
        html.dataset.theme = next;
        syncThemeColor();
      }
      // On Profiel: keep "Thema" in step, or saving that form would put the old theme back.
      var radio = document.querySelector('input[name=theme][value="' + next + '"]');
      var shown = document.querySelector("[data-theme-name]");
      if (radio) radio.checked = true;
      if (radio && shown) shown.textContent = radio.nextElementSibling.textContent;
      document.cookie = "theme=" + next + "; max-age=31536000; path=/; samesite=lax" + secure;
      btn.setAttribute("aria-label", LABEL[next]);
      btn.title = LABEL[next];
    });
  });
  // Filters apply as soon as a choice changes (the "Toon" button is the no-JS fallback).
  root.querySelectorAll("form[data-autosubmit]").forEach(function (form) {
    form.addEventListener("change", function () {
      var params = new URLSearchParams(new FormData(form));
      Array.from(params.keys()).forEach(function (k) { if (!params.get(k)) params.delete(k); });
      var q = params.toString();
      go(form.getAttribute("action") + (q ? "?" + q : ""), true);
    });
  });
  // "Ruil voorstellen": pick one of your own offers, or type the shift in. The hidden block is
  // disabled, so the browser neither validates nor sends it.
  root.querySelectorAll("form[data-source]").forEach(function (form) {
    form.addEventListener("change", function (e) {
      if (e.target.name !== "source") return;
      form.dataset.source = e.target.value;
      form.querySelectorAll(".only-own").forEach(function (f) { f.disabled = e.target.value !== "own"; });
      form.querySelectorAll(".only-typed").forEach(function (f) { f.disabled = e.target.value !== "typed"; });
    });
  });
  // Werkplek follows Zaal: a werkplek that lists zalen (data-halls) is only offered for those.
  // The options are rebuilt rather than hidden, because iOS ignores hidden <option>s.
  root.querySelectorAll("select[name=hall], select[name=offer_hall]").forEach(function (hall) {
    var form = hall.form;
    var place = form && form.querySelector("select[name=workplace], select[name=offer_workplace]");
    if (!place) return;
    var all = Array.prototype.slice.call(place.options);
    function filter() {
      var chosen = place.value, h = hall.value;
      place.innerHTML = "";
      all.forEach(function (o) {
        var halls = o.dataset.halls ? o.dataset.halls.split("|") : [];
        if (!h || !halls.length || halls.indexOf(h) !== -1) place.appendChild(o);
      });
      place.value = chosen;
    }
    hall.addEventListener("change", filter);
    filter();
  });
  // "Alle diensten behalve R en Inwerk": what you tick yourself is no longer left out.
  root.querySelectorAll("[data-special]").forEach(function (box) {
    var label = box.closest(".types").querySelector("[data-without]");
    box.addEventListener("change", function () {
      var left = Array.from(box.querySelectorAll("input:not(:checked)")).map(function (i) { return i.value; });
      var last = left.pop();
      label.hidden = !last;
      if (last) label.textContent = "behalve " + (left.length ? left.join(", ") + " en " : "") + last;
    });
  });
  // Dagdeel on "Geven": fill in typical start/end times (still editable by hand).
  root.querySelectorAll("[data-daypart-fill]").forEach(function (box) {
    box.addEventListener("change", function (e) {
      var form = box.closest("form");
      if (e.target.name !== "fill" || !form) return;
      form.elements.start.value = e.target.dataset.start;
      form.elements.end.value = e.target.dataset.end;
    });
  });
  // An end time before the begin time: say it runs past midnight (or that it looks like a typo;
  // the server refuses more than 12 hours either way).
  root.querySelectorAll('input[type=time][name$="end"]').forEach(function (endEl) {
    var form = endEl.form;
    var startEl = form && form.elements[endEl.name.replace(/end$/, "start")];
    if (!startEl) return;
    var hint = document.createElement("p");
    hint.className = "meta overnight-hint";
    hint.setAttribute("aria-live", "polite");
    (endEl.closest(".timerow") || endEl.closest(".field").parentNode).after(hint);
    function update() {
      var s = startEl.value, e = endEl.value, text = "";
      if (s && e && e < s) {
        var mins = (+e.slice(0, 2) * 60 + +e.slice(3)) - (+s.slice(0, 2) * 60 + +s.slice(3)) + 1440;
        text = mins <= 720 ? "Loopt door tot de volgende dag." : "De eindtijd ligt vóór de begintijd.";
      }
      hint.textContent = text;
      hint.hidden = !text;
    }
    form.addEventListener("input", update);
    form.addEventListener("change", update);
    update();
  });
  // Beheer, Zalen en tijden and Soorten: the names are pills (each a text field, so tap to rename),
  // × removes one, Enter in the dashed field adds one. Nothing is saved until Opslaan; without
  // JavaScript every pill is simply a text field and an empty one is dropped on save.
  root.querySelectorAll("form[data-venue]").forEach(function (form) {
    var dirty = form.querySelector("[data-dirty]");
    var template = form.querySelector("[data-new-zaal]");
    var addBtn = form.querySelector("[data-add-zaal]");
    var added = 0;
    function touch() { if (dirty) dirty.hidden = false; }
    // The closed line of a zaal says what's in it, also while you're still editing.
    function retitle(block) {
      if (!block) return;
      var places = Array.from(block.querySelectorAll(".chip input")).map(function (i) { return i.value.trim(); }).filter(Boolean);
      block.querySelector("[data-zaal-name]").textContent = block.querySelector(".zaal-name").value.trim() || "Nieuwe zaal";
      block.querySelector("[data-zaal-places]").textContent = places.join(", ") || "nog geen werkplekken";
    }
    function fit(input) { input.size = Math.max(4, input.value.length + 1); }
    function makeChip(from, value) {
      var span = document.createElement("span");
      span.className = "chip is-new";
      var input = document.createElement("input");
      input.name = from.name; input.value = value; input.maxLength = from.maxLength;
      input.setAttribute("aria-label", from.placeholder.replace("+ ", ""));
      fit(input);
      var x = document.createElement("button");
      x.type = "button"; x.className = "chip-x"; x.textContent = "×";
      x.setAttribute("aria-label", value + " weghalen");
      span.append(input, x);
      return span;
    }
    form.querySelectorAll(".chip input").forEach(fit);
    form.querySelectorAll(".chip-x, [data-remove-zaal]").forEach(function (b) { b.hidden = false; });
    var blank = template && template.firstElementChild.cloneNode(true);
    if (template) template.remove();
    if (addBtn && blank) addBtn.parentNode.hidden = false;
    form.addEventListener("input", function (e) {
      if (e.target.closest(".chip")) fit(e.target);
      retitle(e.target.closest("[data-zaal]"));
      touch();
    });
    form.addEventListener("click", function (e) {
      var x = e.target.closest(".chip-x");
      if (x) {
        var zaal = x.closest("[data-zaal]");
        x.closest(".chip").querySelector("input").disabled = true; // gone for Opslaan right away
        leave(x.closest(".chip"), function () { retitle(zaal); });
        touch(); return;
      }
      var rm = e.target.closest("[data-remove-zaal]");
      if (rm) {
        var block = rm.closest("[data-zaal]");
        var n = block.querySelectorAll(".chip").length;
        if (n && !window.confirm("Deze zaal met " + n + (n === 1 ? " werkplek" : " werkplekken") + " weghalen? Pas na Opslaan is het definitief.")) return;
        block.querySelectorAll("input").forEach(function (i) { i.disabled = true; });
        leave(block); touch(); return;
      }
      if (e.target.closest("[data-add-zaal]")) {
        var fresh = blank.cloneNode(true);
        var key = "n" + (++added);
        fresh.querySelector("[name=hall_key]").value = key;
        fresh.querySelector(".chip-new").name = "places_" + key;
        fresh.querySelector("[data-remove-zaal]").hidden = false;
        fresh.open = true;
        retitle(fresh);
        addBtn.parentNode.before(fresh);
        fresh.querySelector(".zaal-name").focus();
        touch();
      }
    });
    form.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      var t = e.target;
      if (t.matches(".chip-new")) {
        e.preventDefault();
        var value = t.value.trim();
        if (value) { t.parentNode.insertBefore(makeChip(t, value), t); t.value = ""; retitle(t.closest("[data-zaal]")); touch(); }
      } else if (t.matches(".chip input, .zaal-name")) {
        e.preventDefault();
        t.blur();
      }
    });
  });
  // Geven / Nemen: switch in place. The hidden variant's fieldsets are disabled, so the
  // browser neither validates nor submits them.
  root.querySelectorAll("form[data-kind-switch]").forEach(function (form) {
    form.addEventListener("change", function (e) {
      if (e.target.name !== "kind") return;
      form.dataset.kind = e.target.value;
      form.querySelectorAll(".only-offer").forEach(function (f) { f.disabled = e.target.value !== "offer"; });
      form.querySelectorAll(".only-wanted").forEach(function (f) { f.disabled = e.target.value !== "wanted"; });
      form.querySelectorAll(".flash.error, .overnight-hint").forEach(function (n) { n.hidden = true; });
      history.replaceState(history.state, "", e.target.value === "wanted" ? "/plaatsen?soort=gezocht" : "/plaatsen");
    });
  });
  // Plaatsen: say live what's still missing and grey out the button until it's all there. The
  // button stays tappable: tapping it early jumps to the first missing field and turns the
  // hint red. Without JavaScript the server's message does the same job.
  root.querySelectorAll("form:has([data-need-submit])").forEach(function (form) {
    var hint = form.querySelector("[data-need-hint]");
    var btn = form.querySelector("[data-need-submit]");
    var tried = false;
    function missing() {
      // Fields in a disabled fieldset (the other Geven / Nemen variant) don't count.
      return Array.from(form.querySelectorAll("[data-need]:not(:disabled)")).filter(function (el) {
        return el.validity.valueMissing;
      });
    }
    function update() {
      var list = missing(), names = [];
      list.forEach(function (el) { if (names.indexOf(el.dataset.need) < 0) names.push(el.dataset.need); });
      if (!list.length) tried = false;
      hint.textContent = names.length ? "Nog nodig: " + names.join(", ") : "";
      hint.hidden = !names.length;
      hint.classList.toggle("is-bad", tried);
      btn.setAttribute("aria-disabled", names.length ? "true" : "false");
      return list;
    }
    form.addEventListener("input", update);
    form.addEventListener("change", update);
    form.addEventListener("submit", function (e) {
      var list = update();
      if (!list.length) return;
      e.preventDefault();
      tried = true;
      update();
      list[0].focus();
      list[0].scrollIntoView({ block: "center" });
    });
    update();
  });
}

// "Are you sure?" for destructive forms (data-confirm) and single buttons (data-confirm-click).
// A link to one shift (#l42, e.g. after reacting) or one line (#email) opens it.
function openTarget() {
  var el = location.hash && document.getElementById(location.hash.slice(1));
  if (el && el.tagName === "DETAILS") el.open = true;
}
window.addEventListener("hashchange", openTarget);

document.addEventListener("submit", function (e) {
  var msg = e.target.dataset.confirm;
  if (msg && !window.confirm(msg)) e.preventDefault();
});
document.addEventListener("click", function (e) {
  var btn = e.target.closest("[data-confirm-click]");
  if (btn && !window.confirm(btn.dataset.confirmClick)) e.preventDefault();
});

// ------------------------------------------------------------ motion that CSS can't do
// Fade something away, then remove it.
function leave(el, done) {
  function end() { el.remove(); if (done) done(); }
  if (!el.animate || !el.isConnected) return end();
  var small = reducedMotion() ? {} : { transform: "scale(.9)" };
  el.animate([{}, Object.assign({ opacity: 0 }, small)], { duration: 150, easing: EASE, fill: "forwards" });
  setTimeout(end, 150); // not onfinish: that waits while the page isn't being drawn
}

// Safari can't yet animate a <details> to its own height in CSS, so it's measured here.
var CSS_OPENS = window.CSS && CSS.supports("interpolate-size", "allow-keywords");
document.addEventListener("click", function (e) {
  var summary = e.target.closest("summary"), d = summary && summary.parentElement;
  if (!d || CSS_OPENS || e.defaultPrevented || !d.animate || reducedMotion()) return;
  if (e.target.closest("a, button")) return;
  e.preventDefault();
  var from = d.offsetHeight, open = !d.open || d.dataset.closing !== undefined;
  if (d.sliding) { d.sliding.cancel(); clearTimeout(d.slideTimer); }
  d.open = open;
  var to = d.offsetHeight;
  if (open) delete d.dataset.closing; else { d.open = true; d.dataset.closing = ""; }
  d.sliding = d.animate([{ height: from + "px", overflow: "hidden" }, { height: to + "px", overflow: "hidden" }],
    { duration: T, easing: EASE });
  d.slideTimer = setTimeout(function () {
    if (!open) { d.open = false; delete d.dataset.closing; }
    d.sliding = null;
  }, T);
});

// ------------------------------------------------------------ instant navigation
// Pages are a few KB. The four tabs are fetched in the background, and following an in-app
// link swaps the page in place instead of reloading it. Forms (POST) still load normally.
var TABS = ["/aangeboden", "/gezocht", "/mijn", "/plaatsen"];
// Opening these changes something (marks read, hides the banner): never fetched ahead of time.
var ONCE = ["/meldingen", "/help"];
var FRESH_MS = 20000;
var cache = new Map(); // url -> {at, promise}

function fetchPage(url, prefetch) {
  var hit = cache.get(url);
  if (hit && Date.now() - hit.at < FRESH_MS) return hit.promise;
  var promise = fetch(url, {
    credentials: "same-origin",
    headers: Object.assign({ "X-App-Version": VERSION }, prefetch ? { "X-Prefetch": "1" } : {}),
  }).then(function (r) {
    if (!r.ok || r.redirected || !(r.headers.get("content-type") || "").includes("text/html")) {
      throw new Error("not swappable");
    }
    return r.text();
  });
  promise.catch(function () { cache.delete(url); });
  cache.set(url, { at: Date.now(), promise: promise });
  return promise;
}

function reducedMotion() {
  return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

// The marker on the current tab (the bar above it on phones, the line under it on wider
// screens) slides over from the tab you came from. The page itself is new after a swap, so
// this measures the old marker first and animates the new one from there.
function currentTab() { return document.querySelector('.tabbar a[aria-current="page"]'); }
function slideTabMarker(from) {
  var to = currentTab();
  if (!from || !to || reducedMotion() || !to.animate) return;
  var a = from, b = to.getBoundingClientRect();
  var dx = (a.left + a.width / 2) - (b.left + b.width / 2);
  if (Math.abs(dx) < 1) return;
  try {
    to.animate(
      [{ transform: "translateX(" + dx + "px) scaleX(" + (a.width / b.width) + ")" }, { transform: "none" }],
      { duration: 280, easing: EASE, pseudoElement: "::before" }
    );
  } catch (err) { /* older browsers can't animate pseudo-elements: no slide, no harm */ }
}

// Which way the page moves (style.css, "motion"): a page further in comes from the right, going
// back returns it there; the tabs lie side by side; the same page again (a filter) cross-fades.
function depth(path) { return TABS.indexOf(path) >= 0 ? 0 : /^\/beheer\/./.test(path) ? 2 : 1; }
function direction(from, to, popped) {
  if (from === to) return "fade";
  var step = depth(to) - depth(from);
  if (!step && !depth(to)) return TABS.indexOf(to) > TABS.indexOf(from) ? "next" : "prev";
  if (popped) return popped < 0 ? "back" : "forward";
  return step < 0 ? "back" : "forward";
}

function swap(html, url, push, dir, y) {
  var doc = new DOMParser().parseFromString(html, "text/html");
  var old = currentTab();
  var from = old && old.getBoundingClientRect();
  var apply = function () {
    document.title = doc.title;
    if (push) {
      history.replaceState({ n: visit, y: window.scrollY }, ""); // to come back to
      history.pushState({ n: ++visit }, "", url);
    }
    shownPath = location.pathname;
    document.body.replaceWith(doc.body);
    var hash = url.split("#")[1];
    var target = hash && document.getElementById(hash);
    if (target) target.scrollIntoView(); else window.scrollTo(0, y || 0);
    init(document);
    slideTabMarker(from);
    liveSoon(300); // this page may come from the cache
  };
  if (!dir) return apply();
  if (!document.startViewTransition) { // older Safari: only the new page moves
    apply();
    var x = { next: 28, forward: 28, prev: -28, back: -28 }[dir] || 0;
    if (!reducedMotion()) document.querySelector("main").animate(
      [{ opacity: 0, transform: "translateX(" + x + "px)" }, { opacity: 1, transform: "none" }],
      { duration: T, easing: EASE });
    return;
  }
  document.documentElement.dataset.nav = dir;
  var move = moving = document.startViewTransition(apply);
  move.ready.catch(function () { /* skipped: the page is there, it just didn't move */ });
  move.finished.catch(function () {}).then(function () {
    if (moving === move) delete document.documentElement.dataset.nav;
  });
}

var visit = (history.state && history.state.n) || 0; // counts up with every page, to tell back from forward
var shownPath = location.pathname, moving = null, asked = 0;

// popped: a number when the browser's back (< 0) or forward button did it; still: don't animate.
function go(url, push, popped, y, still) {
  var page = url.split("#")[0], path = page.split("?")[0], mine = ++asked;
  var dir = still ? "" : direction(shownPath, path, popped);
  var once = ONCE.indexOf(path) >= 0;
  if (once) cache.delete(page);
  fetchPage(page, false).then(function (html) {
    if (once) { cache.clear(); bellStamp = null; pageStale = false; } // it changed what the other pages say
    if (mine === asked) swap(html, url, push, dir, y); // else you've tapped something else since
  }).catch(function () { if (mine === asked) location.href = url; });
}

function swappable(a) {
  if (!a || a.target || a.hasAttribute("download") || a.dataset.noswap !== undefined) return false;
  var u = new URL(a.href, location.href);
  if (u.origin !== location.origin) return false;
  if (u.pathname === location.pathname && u.search === location.search && u.hash) return false;
  return TABS.indexOf(u.pathname) >= 0 || ONCE.indexOf(u.pathname) >= 0 ||
    u.pathname === "/account" || u.pathname === "/privacy" || /^\/beheer(\/[a-z]+)?$/.test(u.pathname);
}

document.addEventListener("click", function (e) {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  var a = e.target.closest("a[href]");
  if (!swappable(a)) return;
  e.preventDefault();
  var u = new URL(a.href, location.href);
  go(u.pathname + u.search + u.hash, true);
});

// Start loading the moment a finger touches a link, ~100 ms before the click fires.
document.addEventListener("pointerdown", function (e) {
  var a = e.target.closest("a[href]");
  if (swappable(a)) {
    var u = new URL(a.href, location.href);
    if (ONCE.indexOf(u.pathname) < 0) fetchPage(u.pathname + u.search, true);
  }
}, { passive: true });

window.addEventListener("popstate", function (e) {
  var state = e.state || {}, n = state.n || 0, popped = n < visit ? -1 : 1;
  visit = n;
  // After a swipe from the edge the phone has already shown the page sliding.
  go(location.pathname + location.search + location.hash, false, popped, state.y, e.hasUAVisualTransition);
});

function prefetchTabs() {
  if (!document.querySelector(".tabbar")) return; // not logged in
  var conn = navigator.connection;
  if (conn && (conn.saveData || /2g/.test(conn.effectiveType || ""))) return;
  TABS.forEach(function (path) {
    if (path !== location.pathname) fetchPage(path, true).catch(function () {});
  });
}

// ------------------------------------------------------------ live boards
// While Geven or Nemen is on screen, ask every few seconds which cards are on it and fetch only
// the new and changed ones (services/live.py). A card you have open is left alone, and what you
// are looking at stays where it is on the screen.
var LIVE_MS = 5000;
var touching = false, liveBusy = false, liveTimer;
["pointerdown", "pointerup", "pointercancel"].forEach(function (type) {
  document.addEventListener(type, function () { touching = type === "pointerdown"; }, { passive: true });
});

function liveSoon(ms) {
  clearTimeout(liveTimer);
  // Spread out, so sixty phones don't all ask in the same instant.
  liveTimer = setTimeout(liveCheck, ms === undefined ? LIVE_MS * (0.8 + Math.random() * 0.4) : ms);
}

function liveGet(url) {
  return fetch(url, { credentials: "same-origin", redirect: "error", headers: { "X-App-Version": VERSION } }).then(function (r) {
    if (!r.ok) throw new Error("live " + r.status);
    return r;
  });
}

function liveCheck() {
  var list = document.querySelector("[data-live]");
  if (!list || document.hidden || liveBusy) return liveSoon();
  liveBusy = true;
  var url = list.dataset.live + location.search, state;
  liveGet(url).then(function (r) { return r.json(); }).then(function (s) {
    state = s;
    if (state.at <= +list.dataset.liveAt) return null; // older than what's on screen
    var ids = state.cards.filter(function (c) {
      var card = document.getElementById("l" + c[0]);
      return !card || (card.dataset.stamp !== c[1] && !card.open);
    }).map(function (c) { return c[0]; }).slice(0, 200); // the rest follows next time
    if (!ids.length) return "";
    return liveGet(url + (location.search ? "&" : "?") + "kaarten=" + ids.join(","))
      .then(function (r) { return r.text(); });
  }).then(function (html) {
    // Not while a finger is down, or after moving to another page in the meantime.
    if (html !== null && !touching && list.isConnected) liveApply(list, state, html);
  }).catch(function () { /* offline, a deploy, logged out: try again later */ })
    .then(function () { liveBusy = false; liveSoon(); });
}

// The card you're looking at stays put: whatever is added above it is scrolled away. Call this
// before changing the page, and what it returns afterwards.
function anchorTo(cards) {
  var anchor = window.scrollY > 0 || cards.some(function (c) { return c.open; })
    ? cards.find(function (c) { return c.open && c.getBoundingClientRect().bottom > 0; }) ||
      cards.find(function (c) { return c.getBoundingClientRect().bottom > 60; })
    : null;
  var top = anchor && anchor.getBoundingClientRect().top;
  return function () {
    var still = anchor && anchor.id && document.getElementById(anchor.id);
    if (still) window.scrollBy({ top: still.getBoundingClientRect().top - top, behavior: "instant" });
  };
}

function liveApply(list, state, html) {
  var fresh = new Map(), box = document.createElement("div");
  box.innerHTML = html;
  init(box);
  Array.from(box.children).forEach(function (card) { fresh.set(card.id, card); });

  var cards = Array.from(list.children);
  var stayPut = anchorTo(cards);
  var focused = document.activeElement;

  var on = new Set(state.cards.map(function (c) { return "l" + c[0]; }));
  cards.forEach(function (card) {
    if (on.has(card.id)) return;
    if (card.open) card.classList.add("is-gone"); // you're reading it: grey it out, don't pull it away
    else card.remove();
  });
  var previous = null;
  state.cards.forEach(function (c) {
    var id = "l" + c[0], now = document.getElementById(id), next = fresh.get(id);
    if (now && next && !now.open) {
      now.replaceWith(next);
      if (now.contains(focused)) next.querySelector("summary").focus({ preventScroll: true });
      now = next;
    } else if (!now && next) {
      next.classList.add("is-new");
      now = next;
    }
    if (!now) return;
    now.classList.remove("is-gone");
    var place = previous ? previous.nextElementSibling : list.firstElementChild;
    while (place && place !== now && place.classList.contains("is-gone")) place = place.nextElementSibling;
    if (place !== now) list.insertBefore(now, place);
    previous = now;
  });

  stayPut();
  list.dataset.liveAt = state.at;
  var empty = document.querySelector("[data-live-empty]");
  if (empty) empty.hidden = state.cards.length > 0;
  var count = document.querySelector("[data-live-count]");
  if (count) count.textContent = state.shown + " van " + state.total;
  var tab = currentTab(), badge = tab && tab.querySelector("b");
  if (tab && !badge && state.total) badge = tab.appendChild(document.createElement("b"));
  if (badge) { badge.textContent = state.total; badge.hidden = !state.total; }
}

// ------------------------------------------------------------ live bell
// Once a second: is there something new for you? Then the bell counts up, a message slides in,
// and Mijn or Meldingen, if that's what you're looking at, is brought up to date.
var BELL_MS = 1000;
var TOAST_MS = 6000; // the bar in .toast::after runs just as long
var bellStamp = null, bellNewest = 0, pageStale = false, bellTimer;

function bellSoon(ms) {
  clearTimeout(bellTimer);
  bellTimer = setTimeout(bellCheck, ms);
}

function bellCheck() {
  var bell = document.querySelector(".bell[data-live-at]");
  if (!bell || document.hidden) return bellSoon(BELL_MS);
  liveGet("/live/meldingen").then(function (r) { return r.json(); }).then(function (now) {
    bell = document.querySelector(".bell[data-live-at]");
    if (bell && now.at > +bell.dataset.liveAt) bellApply(bell, now);
    if (pageStale) return refreshPage();
  }).then(function () { bellSoon(BELL_MS); }, function () { bellSoon(10 * BELL_MS); });
}

function bellApply(bell, now) {
  var dot = bell.querySelector(".dot"), shown = dot ? +dot.textContent : 0;
  // The first answer after a page load: something may have come in since the page was made.
  var changed = bellStamp === null ? now.unread !== shown : now.stamp !== bellStamp;
  var id = now.newest ? now.newest[0] : 0;
  if (changed) {
    cache.clear(); // the other tabs were fetched before this
    pageStale = true;
    if (id > bellNewest && now.unread > shown) toast(now.newest[1], now.newest[2]);
    else if (id < bellNewest) clearToast(); // it was taken back
  }
  bellStamp = now.stamp;
  bellNewest = Math.max(bellNewest, id);
  if (now.unread === shown) return;
  if (!dot) { dot = document.createElement("span"); dot.className = "dot"; bell.appendChild(dot); }
  if (now.unread) dot.textContent = now.unread; else dot.remove();
  bell.setAttribute("aria-label", "Meldingen" + (now.unread ? ", " + now.unread + " nieuw" : ""));
}

function clearToast() {
  document.querySelectorAll(".toast").forEach(function (t) { t.remove(); });
}

function toast(text, link) {
  clearToast();
  var box = document.createElement("div"), a = document.createElement("a"), x = document.createElement("button");
  box.className = "toast";
  box.setAttribute("role", "status");
  a.href = link;
  a.textContent = text;
  x.type = "button";
  x.className = "notif-x";
  x.textContent = "×";
  x.setAttribute("aria-label", "Sluiten");
  x.addEventListener("click", function () { leave(box); });
  box.append(a, x);
  document.body.appendChild(box);
  setTimeout(function () { leave(box); }, TOAST_MS);
}

// Mijn and Meldingen: replace the content, but not under a finger or while a form is being
// filled in (then it's tried again a second later).
function refreshPage() {
  var page = document.querySelector("[data-live-page]");
  if (!page) { pageStale = false; return; }
  function busy() {
    return touching || page.querySelector("details.offer[open]") ||
      (page.contains(document.activeElement) && document.activeElement.matches("input, select, textarea"));
  }
  if (busy()) return;
  return liveGet(location.pathname + location.search).then(function (r) { return r.text(); }).then(function (html) {
    var fresh = new DOMParser().parseFromString(html, "text/html").querySelector("[data-live-page]");
    if (!fresh || !page.isConnected || busy()) return;
    page.querySelectorAll("details[id][open]").forEach(function (d) {
      var same = fresh.querySelector("#" + d.id);
      if (same) same.open = true;
    });
    init(fresh);
    var stayPut = anchorTo(Array.from(page.querySelectorAll("details.shift")));
    page.replaceWith(fresh);
    stayPut();
    pageStale = false;
  });
}

document.addEventListener("visibilitychange", function () {
  if (!document.hidden) { liveSoon(0); bellSoon(0); }
});

init(document);
liveSoon();
bellSoon(BELL_MS);
if (window.requestIdleCallback) requestIdleCallback(prefetchTabs, { timeout: 1500 });
else setTimeout(prefetchTabs, 300);
