/* hearthglyph's website: themes, embers, animated cards and buttons, copy buttons, search,
   the lightbox and the contents. No libraries. Every part checks for what it needs, so a page
   without it is fine. */
(function () {
  "use strict";
  var ROOT = document.documentElement.getAttribute("data-root") || "";
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var store = {
    get: function (k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  };

  // ------------------------------------------------------------------------------- themes
  var THEMES = window.HG_THEMES || ["ember"];
  function setTheme(name, save) {
    if (THEMES.indexOf(name) < 0) name = "ember";
    document.documentElement.setAttribute("data-theme", name);
    if (save) store.set("hg-theme", name);
    document.querySelectorAll("[data-theme-choice]").forEach(function (b) {
      b.setAttribute("aria-checked", b.getAttribute("data-theme-choice") === name ? "true" : "false");
    });
    brand(name);
    window.dispatchEvent(new CustomEvent("hg-theme", { detail: name }));
  }
  // Kindle in the theme's colours: the icon, the favicon and the banner each have a picture for
  // every theme but ember (whose are the originals), in images/brand/themes/<theme>/.
  function brand(name) {
    document.querySelectorAll("[data-brand]").forEach(function (el) {
      var attr = el.tagName === "LINK" ? "href" : "src";
      var now = el.getAttribute(attr), file = el.getAttribute("data-brand");
      var base = now.slice(0, now.indexOf("images/brand/") + "images/brand/".length);
      var want = base + (name === "ember" ? "" : "themes/" + name + "/") + file;
      if (now !== want) el.setAttribute(attr, want);
    });
  }
  window.hgTheme = function () { return document.documentElement.getAttribute("data-theme") || "ember"; };
  document.querySelectorAll("[data-theme-choice]").forEach(function (b) {
    b.addEventListener("click", function () { setTheme(b.getAttribute("data-theme-choice"), true); closeMenus(); });
  });
  setTheme(window.hgTheme(), false);

  // -------------------------------------------------------------------------- menus, nav
  function closeMenus(except) {
    document.querySelectorAll(".drop.open").forEach(function (d) {
      if (d !== except) { d.classList.remove("open"); var b = d.querySelector("[aria-expanded]"); if (b) b.setAttribute("aria-expanded", "false"); }
    });
  }
  document.querySelectorAll(".drop > button").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      var d = btn.parentElement, open = !d.classList.contains("open");
      closeMenus(d);
      d.classList.toggle("open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  });
  document.addEventListener("click", function () { closeMenus(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { closeMenus(); closeLightbox(); } });
  var burger = document.querySelector(".burger"), links = document.querySelector(".links");
  if (burger && links) {
    burger.addEventListener("click", function (e) {
      e.stopPropagation();
      var open = !links.classList.contains("open");
      links.classList.toggle("open", open);
      burger.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  // ------------------------------------------------------------------------------ embers
  // Glyphs rise and fade like sparks from a hearth, in the theme's own colours.
  var GLYPHS = "✦✧·•*+⁂※˙∙◦▴⋆<>{}/|".split("");
  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#ff8c42"; }
  function embers(canvas) {
    var ctx = canvas.getContext("2d"); if (!ctx) return;
    var parts = [], colours = [], w = 0, h = 0, dpr = Math.min(2, window.devicePixelRatio || 1), last = 0, running = true, started = false;
    var density = parseFloat(canvas.getAttribute("data-density") || "1"), mono = css("--mono");
    function palette() { colours = [css("--accent"), css("--accent2"), css("--warn"), css("--bad")]; }
    function size() {
      var r = canvas.getBoundingClientRect(); w = r.width; h = r.height;
      canvas.width = Math.max(1, w * dpr); canvas.height = Math.max(1, h * dpr); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function spawn(anywhere) {
      return { x: Math.random() * w, y: anywhere ? Math.random() * h : h + 10, life0: 0, vy: 14 + Math.random() * 38, vx: (Math.random() - .5) * 10,
               life: anywhere ? Math.random() * 3 : 0, max: 4 + Math.random() * 6, size: 9 + Math.random() * 15, g: GLYPHS[(Math.random() * GLYPHS.length) | 0],
               c: colours[(Math.random() * colours.length) | 0], wob: Math.random() * 6.28, spin: (Math.random() - .5) * .8 };
    }
    function frame(t) {
      if (!running) return;
      var dt = Math.min(.05, (t - last) / 1000 || .016); last = t;
      ctx.clearRect(0, 0, w, h);
      var want = Math.round(w * h / 9000 * density);
      while (parts.length < want) parts.push(spawn(!started));
      started = true;
      for (var i = parts.length - 1; i >= 0; i--) {
        var p = parts[i];
        p.life += dt; p.y -= p.vy * dt; p.wob += dt * 1.7; p.x += (p.vx + Math.sin(p.wob) * 8) * dt;
        var k = p.life / p.max;
        if (k >= 1 || p.y < -20) { parts[i] = spawn(false); continue; }
        var a = k < .15 ? k / .15 : 1 - (k - .15) / .85;
        ctx.globalAlpha = Math.max(0, a) * .75;
        ctx.fillStyle = p.c; ctx.shadowColor = p.c; ctx.shadowBlur = 12;
        ctx.save(); ctx.translate(p.x, p.y); ctx.rotate(p.spin * p.life);
        ctx.font = p.size + "px " + mono;
        ctx.fillText(p.g, 0, 0); ctx.restore();
      }
      ctx.globalAlpha = 1;
      requestAnimationFrame(frame);
    }
    palette(); size();
    window.addEventListener("resize", size);
    window.addEventListener("hg-theme", function () { palette(); parts.forEach(function (p) { p.c = colours[(Math.random() * colours.length) | 0]; }); });
    if (reduce) { for (var i = 0; i < 30; i++) parts.push(spawn(true)); frame(0); running = false; return; }
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (es) {
        es.forEach(function (e) { var was = running; running = e.isIntersecting; if (running && !was) requestAnimationFrame(frame); });
      }).observe(canvas);
    }
    document.addEventListener("visibilitychange", function () {
      var was = running; running = !document.hidden; if (running && !was) requestAnimationFrame(frame);
    });
    requestAnimationFrame(frame);
  }
  document.querySelectorAll("canvas.embers").forEach(embers);

  // -------------------------------------------------------------------- cards and reveal
  document.querySelectorAll(".card").forEach(function (card) {
    if (reduce) return;
    card.addEventListener("pointermove", function (e) {
      var r = card.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      card.style.setProperty("--mx", (x * 100) + "%"); card.style.setProperty("--my", (y * 100) + "%");
      if (card.matches("a.card, .card.lift")) {
        card.style.setProperty("--ry", ((x - .5) * 7) + "deg"); card.style.setProperty("--rx", ((.5 - y) * 6) + "deg");
      }
    });
    card.addEventListener("pointerleave", function () { card.style.setProperty("--rx", "0deg"); card.style.setProperty("--ry", "0deg"); });
  });
  var reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && !reduce) {
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
    }, { rootMargin: "0px 0px -8% 0px" });
    reveals.forEach(function (el, i) { el.style.setProperty("--d", ((i % 6) * 0.07) + "s"); io.observe(el); });
  } else {
    reveals.forEach(function (el) { el.classList.add("in"); });
  }

  // ------------------------------------------------------------------------ button ripple
  document.addEventListener("pointerdown", function (e) {
    var b = e.target.closest && e.target.closest(".btn");
    if (!b || reduce) return;
    var r = b.getBoundingClientRect(), s = Math.max(r.width, r.height), dot = document.createElement("span");
    dot.className = "ripple"; dot.style.width = dot.style.height = s + "px";
    dot.style.left = (e.clientX - r.left - s / 2) + "px"; dot.style.top = (e.clientY - r.top - s / 2) + "px";
    b.appendChild(dot); setTimeout(function () { dot.remove(); }, 650);
  });

  // ------------------------------------------------------------------- code: copy, colour
  function copy(text, btn) {
    function done() { if (!btn) return; var t = btn.textContent; btn.textContent = "copied"; btn.classList.add("done");
      setTimeout(function () { btn.textContent = t; btn.classList.remove("done"); }, 1400); }
    if (navigator.clipboard && window.isSecureContext) { navigator.clipboard.writeText(text).then(done, function () { fallback(); }); }
    else fallback();
    function fallback() {
      var ta = document.createElement("textarea"); ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select(); try { document.execCommand("copy"); done(); } catch (e) { /* nothing to do */ } ta.remove();
    }
  }
  window.hgCopy = copy;
  document.querySelectorAll("[data-copy]").forEach(function (b) {
    b.addEventListener("click", function () { copy(b.getAttribute("data-copy"), b); });
  });
  var PY_KW = /^(False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield|self)$/;
  function esc(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
  function highlightPython(src) {
    var out = "", re = /(#[^\n]*)|("""[\s\S]*?"""|'''[\s\S]*?'''|[rbfu]{0,2}"(?:\\.|[^"\\\n])*"|[rbfu]{0,2}'(?:\\.|[^'\\\n])*')|(@[A-Za-z_][\w.]*)|(\b\d[\d_.]*(?:e[+-]?\d+)?j?\b)|([A-Za-z_]\w*)(?=\s*\()|([A-Za-z_]\w*)/g, m, at = 0;
    while ((m = re.exec(src))) {
      out += esc(src.slice(at, m.index)); at = re.lastIndex;
      if (m[1]) out += '<span class="tok-c">' + esc(m[1]) + "</span>";
      else if (m[2]) out += '<span class="tok-s">' + esc(m[2]) + "</span>";
      else if (m[3]) out += '<span class="tok-d">' + esc(m[3]) + "</span>";
      else if (m[4]) out += '<span class="tok-n">' + esc(m[4]) + "</span>";
      else if (m[5]) out += PY_KW.test(m[5]) ? '<span class="tok-k">' + m[5] + "</span>" : '<span class="tok-f">' + esc(m[5]) + "</span>";
      else out += PY_KW.test(m[6]) ? '<span class="tok-k">' + m[6] + "</span>" : esc(m[6]);
    }
    return out + esc(src.slice(at));
  }
  function highlightShell(src) {
    return src.split("\n").map(function (line) {
      var i = line.indexOf(" #"), hash = line.charAt(0) === "#" ? 0 : i;
      if (hash < 0) return esc(line);
      return esc(line.slice(0, hash)) + '<span class="tok-c">' + esc(line.slice(hash)) + "</span>";
    }).join("\n");
  }
  window.hgHighlight = highlightPython;
  document.querySelectorAll(".code").forEach(function (box) {
    var code = box.querySelector("code"); if (!code) return;
    var lang = (code.className.match(/language-(\w+)/) || [])[1] || "";
    var text = code.textContent;
    if (lang === "python" || lang === "py") code.innerHTML = highlightPython(text);
    else if (lang === "sh" || lang === "bash" || lang === "shell" || lang === "console") code.innerHTML = highlightShell(text);
    if (lang) { var tag = document.createElement("span"); tag.className = "lang"; tag.textContent = lang; box.appendChild(tag); }
    var b = document.createElement("button"); b.className = "copy"; b.type = "button"; b.textContent = "copy";
    b.addEventListener("click", function () { copy(text.replace(/\n$/, ""), b); });
    box.appendChild(b);
  });

  // ---------------------------------------------------------------------------- tabs
  document.querySelectorAll("[role=tablist]").forEach(function (list) {
    var tabs = list.querySelectorAll("[role=tab]");
    tabs.forEach(function (t) {
      t.addEventListener("click", function () {
        tabs.forEach(function (o) {
          var on = o === t; o.setAttribute("aria-selected", on ? "true" : "false");
          var p = document.getElementById(o.getAttribute("aria-controls")); if (p) p.hidden = !on;
        });
      });
    });
  });

  // ------------------------------------------------------------------------- lightbox
  var box = null;
  function closeLightbox() { if (box) box.classList.remove("show"); }
  function openLightbox(src, alt) {
    if (!box) {
      box = document.createElement("div"); box.className = "lightbox"; box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true");
      box.innerHTML = "<figure style='margin:0'><img alt=''><p></p></figure>";
      box.addEventListener("click", closeLightbox); document.body.appendChild(box);
    }
    box.querySelector("img").src = src; box.querySelector("img").alt = alt || ""; box.querySelector("p").textContent = alt || "";
    requestAnimationFrame(function () { box.classList.add("show"); });
  }
  document.querySelectorAll(".prose p > img:only-child, .prose td img, [data-zoom]").forEach(function (img) {
    img.addEventListener("click", function (e) {
      if (img.closest("a")) return;
      e.preventDefault(); openLightbox(img.currentSrc || img.src, img.alt);
    });
  });

  // ------------------------------------------------------------------- contents scrollspy
  var toc = document.querySelector(".toc");
  if (toc && "IntersectionObserver" in window) {
    var map = {}; toc.querySelectorAll("a[href^='#']").forEach(function (a) { map[decodeURIComponent(a.getAttribute("href").slice(1))] = a; });
    var current = null;
    var spy = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (e.isIntersecting && map[e.target.id]) {
          if (current) current.classList.remove("on"); current = map[e.target.id]; current.classList.add("on");
        }
      });
    }, { rootMargin: "-10% 0px -75% 0px" });
    document.querySelectorAll(".prose h2[id], .prose h3[id]").forEach(function (h) { spy.observe(h); });
  }

  // ------------------------------------------------------------------- API filter
  var filter = document.querySelector("[data-api-filter]");
  if (filter) {
    var sections = Array.prototype.slice.call(document.querySelectorAll(".api section[data-name]"));
    var sideLinks = Array.prototype.slice.call(document.querySelectorAll(".side a[data-section]"));
    var count = document.querySelector("[data-api-count]");
    filter.addEventListener("input", function () {
      var q = filter.value.trim().toLowerCase(), shown = 0;
      sections.forEach(function (s) {
        var hit = !q || s.getAttribute("data-name").indexOf(q) >= 0;
        var items = s.querySelectorAll("article[data-name]"), any = false;
        items.forEach(function (it) { var ok = hit || it.getAttribute("data-name").indexOf(q) >= 0; it.classList.toggle("hidden", !ok); if (ok) { any = true; shown++; } });
        s.classList.toggle("hidden", !(hit || any));
      });
      sideLinks.forEach(function (a) { var s = document.getElementById(a.getAttribute("data-section")); a.classList.toggle("hidden", !!(s && s.closest("section").classList.contains("hidden"))); });
      if (count) count.textContent = q ? shown + " match" + (shown === 1 ? "" : "es") : "";
    });
  }

  // --------------------------------------------------------------------------- search
  var input = document.querySelector(".search input"), results = document.querySelector(".results"), index = null, sel = -1;
  function load(then) {
    if (index) return then();
    fetch(ROOT + "assets/search.json").then(function (r) { return r.json(); }).then(function (d) { index = d; then(); })
      .catch(function () { index = []; then(); });
  }
  function mark(text, q) {
    var i = text.toLowerCase().indexOf(q); if (i < 0 || !q) return esc(text);
    return esc(text.slice(0, i)) + "<mark>" + esc(text.slice(i, i + q.length)) + "</mark>" + esc(text.slice(i + q.length));
  }
  function search() {
    var q = input.value.trim().toLowerCase();
    if (!q) { results.classList.remove("show"); return; }
    load(function () {
      var words = q.split(/\s+/), hits = [];
      for (var i = 0; i < index.length; i++) {
        var e = index[i], hay = (e.h + " " + e.p).toLowerCase(), ok = true, score = 0;
        for (var j = 0; j < words.length; j++) { var at = hay.indexOf(words[j]); if (at < 0) { ok = false; break; } score += at; }
        if (!ok) continue;
        if (e.h.toLowerCase().indexOf(q) === 0) score -= 1000;
        if (e.k === "page") score -= 300;
        hits.push([score, e]);
      }
      hits.sort(function (a, b) { return a[0] - b[0]; });
      sel = -1;
      results.innerHTML = hits.length ? hits.slice(0, 30).map(function (h) {
        var e = h[1]; return '<a href="' + ROOT + e.u + '">' + mark(e.h, words[0]) + "<small>" + esc(e.p) + "</small></a>";
      }).join("") : '<div class="none">Nothing found for “' + esc(q) + "”</div>";
      results.classList.add("show");
    });
  }
  if (input && results) {
    input.addEventListener("input", search);
    input.addEventListener("focus", function () { load(function () {}); if (input.value) search(); });
    input.addEventListener("keydown", function (e) {
      var items = results.querySelectorAll("a");
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); if (!items.length) return;
        sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items.forEach(function (a, i) { a.classList.toggle("sel", i === sel); }); items[sel].scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter" && items.length) { e.preventDefault(); (items[Math.max(0, sel)]).click(); }
      else if (e.key === "Escape") { input.blur(); results.classList.remove("show"); }
    });
    document.addEventListener("click", function (e) { if (!e.target.closest(".search")) results.classList.remove("show"); });
    document.addEventListener("keydown", function (e) {
      var t = e.target.tagName;
      if (e.key === "/" && t !== "INPUT" && t !== "TEXTAREA" && !e.target.isContentEditable && !e.target.closest(".term")) { e.preventDefault(); input.focus(); }
    });
  }
})();
