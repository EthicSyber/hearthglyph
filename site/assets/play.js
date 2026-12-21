/* The play page: the real hearthglyph, running in Pyodide (Python compiled to WebAssembly),
   drawn into a terminal made of HTML. play/bridge.py does the Python side. */
(function () {
  "use strict";
  var CFG = window.HG_PLAY || {};
  var ROOT = document.documentElement.getAttribute("data-root") || "";
  var params = new URLSearchParams(location.search);
  var PYODIDE = params.get("pyodide") || CFG.pyodide;
  var term = document.getElementById("term"), title = document.getElementById("term-title");
  var status = document.getElementById("term-status"), info = document.getElementById("term-info");
  var bar = document.querySelector(".loadbar i"), errBox = document.getElementById("term-error");
  var coder = document.querySelector(".coder"), code = document.getElementById("code"), examples = document.getElementById("examples");
  if (!term) return;

  var py = null, bridge = null, current = null, failed = null, loading = null, ended = false, cols = CFG.cols || 100, rows = CFG.rows || 30;
  var charW = 0.6, fontPx = 14, mouseDown = null, lastMove = 0;
  var COARSE = !!(window.matchMedia && matchMedia("(pointer: coarse)").matches);   // a phone or tablet

  function say(text, cls) { status.innerHTML = ""; var s = document.createElement("span"); if (cls) s.className = cls; s.textContent = text; status.appendChild(s); }
  function progress(p) { if (bar) bar.style.width = Math.round(p * 100) + "%"; }
  function showError(msg) {
    if (!errBox) return;
    errBox.textContent = msg || ""; errBox.hidden = !msg;
  }
  function bootScreen(lines) {
    term.innerHTML = lines.map(function (l) { return l; }).join("\n") + '\n<span class="cursor">█</span>';
  }

  // ------------------------------------------------------------------------- sizing
  // How wide one character is, per pixel of font size, measured in the terminal's own font
  // with a row as long as the screen (rounding of small sizes adds up along a row).
  function measure() {
    var probe = document.createElement("span"), size = fontPx || 14;
    probe.textContent = new Array(cols + 1).join("M");
    probe.style.cssText = "position:absolute;visibility:hidden;white-space:pre;letter-spacing:0;font-variant-ligatures:none";
    probe.style.font = size + "px " + getComputedStyle(term).fontFamily;
    document.body.appendChild(probe);
    var w = probe.getBoundingClientRect().width / cols / size; probe.remove();
    if (w > 0) charW = w;
  }
  function fit() {
    var styles = getComputedStyle(term);
    var avail = term.clientWidth - parseFloat(styles.paddingLeft) - parseFloat(styles.paddingRight);
    fontPx = Math.max(5, Math.min(17, Math.floor(avail / (cols * charW) * 10) / 10));
    term.style.fontSize = fontPx + "px";
    measure();      // again at the size now shown
    term.style.minHeight = "0";     // the box is exactly the screen's rows, on a phone too
    term.style.height = (rows * fontPx + parseFloat(styles.paddingTop) + parseFloat(styles.paddingBottom)) + "px";
  }
  window.addEventListener("resize", fit);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { measure(); fit(); });

  // --------------------------------------------------------------------------- boot
  function loadScript(src) {
    return new Promise(function (ok, no) {
      var s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = function () { no(new Error("couldn't load " + src)); };
      document.head.appendChild(s);
    });
  }
  function fetchBytes(url) {
    return fetch(url).then(function (r) { if (!r.ok) throw new Error(url + ": " + r.status); return r.arrayBuffer(); });
  }
  function wheelFromPyPI() {
    return fetch("https://pypi.org/pypi/hearthglyph/json").then(function (r) { return r.json(); }).then(function (d) {
      var whl = (d.urls || []).filter(function (u) { return u.packagetype === "bdist_wheel"; })[0];
      if (!whl) throw new Error("no wheel on PyPI");
      return fetchBytes(whl.url).then(function (b) { return { bytes: b, from: "PyPI " + d.info.version }; });
    });
  }
  function boot() {
    if (loading) return loading;
    measure(); fit();
    bootScreen(["<b>hearthglyph</b> in your browser", "", "  loading Python (Pyodide, about 10 MB the first time) …"]);
    say("loading Python …"); progress(.08);
    loading = loadScript(PYODIDE + "pyodide.js").then(function () {
      progress(.3);
      return window.loadPyodide({ indexURL: PYODIDE });
    }).then(function (p) {
      py = p; progress(.65); say("installing hearthglyph …");
      bootScreen(["<b>hearthglyph</b> in your browser", "", "  Python is ready.", "  installing hearthglyph …"]);
      var local = CFG.wheel ? fetchBytes(ROOT + CFG.wheel).then(function (b) { return { bytes: b, from: "this site (" + (CFG.version || "") + ")" }; }) : Promise.reject();
      return local.catch(wheelFromPyPI);
    }).then(function (w) {
      py.unpackArchive(new Uint8Array(w.bytes), "wheel");
      progress(.85);
      return fetch(ROOT + (CFG.bridge || "play/bridge.py")).then(function (r) { return r.text(); }).then(function (src) {
        py.FS.mkdirTree("/home/pyodide/play"); py.FS.writeFile("/home/pyodide/play/bridge.py", src);
        py.runPython("import sys\nsys.path.insert(0, '/home/pyodide/play')");
        bridge = py.pyimport("bridge");
        bridge.theme(window.hgTheme ? window.hgTheme() : "ember");
        var v = py.runPython("import hearthglyph, sys; f'hearthglyph {hearthglyph.__version__} · Python {sys.version.split()[0]}'");
        info.textContent = v + " · from " + w.from;
        progress(1); setTimeout(function () { bar.parentElement.style.visibility = "hidden"; }, 600);
      });
    }).catch(function (e) {
      say("couldn't start: " + e.message, "bad");
      bootScreen(["<b>hearthglyph</b> in your browser", "", "  Something stopped it loading:", "  " + escapeHtml(e.message), "",
                  "  The page needs WebAssembly and a connection to cdn.jsdelivr.net.", "  Or install it: pip install hearthglyph"]);
      loading = null;
      throw e;
    });
    return loading;
  }
  function escapeHtml(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
  function pyMessage(e) {
    var text = String(e && e.message || e), lines = text.trim().split("\n");
    return lines[lines.length - 1].replace(/^\w*Error: /, "").replace(/^NoThreads: /, "");
  }

  // ---------------------------------------------------------------------------- run
  function setPressed(id) {
    document.querySelectorAll("[data-demo]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-demo") === id ? "true" : "false"); });
  }
  function begin(fn, label, id) {
    showError("");
    return boot().then(function () {
      try {
        var t = fn();
        current = { fn: fn, label: label, id: id }; failed = null; ended = false;
        title.textContent = t || label; say(COARSE ? "running · tap the terminal to play" : "running · click the terminal, then use the keys", "ok");
        term.focus({ preventScroll: true });
      } catch (e) {
        say("couldn't start " + label, "bad"); showError(pyMessage(e));
      }
    });
  }
  function startDemo(id) {
    var d = (CFG.demos || []).filter(function (x) { return x.id === id; })[0];
    if (!d) return;
    setPressed(id);
    if (coder) coder.classList.toggle("show", id === "code");
    var hk = document.querySelector(".help-keys"); if (hk) hk.innerHTML = "";
    if (id === "code") { title.textContent = "your code"; if (!bridge) boot(); return; }
    try { history.replaceState(null, "", "#" + id); } catch (e) { /* file:// */ }
    if (document.querySelector(".help-keys")) document.querySelector(".help-keys").innerHTML = (d.keys || []).map(function (k) { return "<span><kbd>" + escapeHtml(k[0]) + "</kbd> " + escapeHtml(k[1]) + "</span>"; }).join("");
    begin(function () { return bridge.start(d.target, cols, rows); }, d.label, id);
  }
  function runCode() {
    var src = code.value;
    begin(function () { return bridge.run_code(src, cols, rows); }, "your code", "code");
  }
  document.querySelectorAll("[data-demo]").forEach(function (b) {
    b.addEventListener("click", function () { startDemo(b.getAttribute("data-demo")); });
  });
  var restart = document.getElementById("restart");
  if (restart) restart.addEventListener("click", function () { var run = current || failed; if (run) begin(run.fn, run.label, run.id); });
  var full = document.getElementById("fullscreen");
  if (full) full.addEventListener("click", function () {
    var el = document.querySelector(".term-shell");
    if (document.fullscreenElement) document.exitFullscreen(); else if (el.requestFullscreen) el.requestFullscreen().then(function () { setTimeout(fit, 100); });
  });
  document.addEventListener("fullscreenchange", function () { setTimeout(fit, 100); });

  // ---------------------------------------------------------------------------- loop
  var last = 0, acc = 0, FRAME = 1 / 30, TYPICAL = 1 / 60;
  function loop() {
    requestAnimationFrame(loop);
    // Time each frame with performance.now() rather than the timestamp the browser hands the
    // callback: Safari's can jump. A reading that still looks wrong counts as one ordinary
    // frame (not as none, which made play crawl), and a slow frame as at most a quarter second.
    var now = performance.now();
    if (!bridge || !current || document.hidden) { last = now; return; }
    var dt = (now - last) / 1000; last = now;
    if (!(dt > 0) || dt > 5) dt = TYPICAL; else if (dt > 0.25) dt = 0.25;
    acc += dt;
    if (acc < FRAME) return;
    var step = acc; acc = 0;
    try {
      var html = bridge.step(step);
      if (html === "") {
        if (!ended) { ended = true; say("the program ended · Enter to start it again, or pick another", "ok"); }
      } else if (html) {
        term.innerHTML = html;
      }
    } catch (e) {
      failed = current; current = null;
      say("it stopped with an error · Restart or Enter to start it again, or pick another", "bad"); showError(pyMessage(e));
    }
  }
  requestAnimationFrame(loop);
  window.addEventListener("hg-theme", function (e) { if (bridge) bridge.theme(e.detail); });

  // --------------------------------------------------------------------------- input
  var NAMES = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "enter", Escape: "escape",
                Backspace: "backspace", Tab: "tab", Delete: "delete", Home: "home", End: "end", PageUp: "pageup",
                PageDown: "pagedown", Insert: "insert", " ": "space" };
  function spec(e) {
    var name = NAMES[e.key];
    if (!name && /^F([1-9]|1[0-2])$/.test(e.key)) name = e.key.toLowerCase();
    var mods = (e.ctrlKey ? "ctrl+" : "") + (e.altKey ? "alt+" : "");
    if (name) return mods + (e.shiftKey && name !== "space" ? "shift+" : "") + name;
    if (e.key.length === 1) {
      if (e.ctrlKey || e.altKey) return mods + (e.altKey && !e.ctrlKey ? e.key : e.key.toLowerCase());
      return e.key;
    }
    return null;
  }
  term.addEventListener("keydown", function (e) {
    if (e.metaKey) return;                                   // leave the browser's own shortcuts alone
    var again = (ended && current) || (!current && failed);
    if (again && e.key === "Enter") { e.preventDefault(); begin(again.fn, again.label, again.id); return; }
    var s = spec(e); if (!s || !bridge || !current) return;
    e.preventDefault(); bridge.key(s);
  });
  term.addEventListener("paste", function (e) {
    var text = (e.clipboardData || window.clipboardData).getData("text");
    if (text && bridge && current) { e.preventDefault(); bridge.paste(text); }
  });
  // The cell under a pointer or finger. Ask the browser which character is really there and
  // count cells along its row: fonts on phones draw some characters (suits, symbols) from other
  // fonts and round small sizes, so position ÷ width drifts. The sum is the fallback.
  function caretAt(x, y) {
    if (document.caretPositionFromPoint) {
      var p = document.caretPositionFromPoint(x, y);
      return p ? { node: p.offsetNode, offset: p.offset } : null;
    }
    if (document.caretRangeFromPoint) {
      var r = document.caretRangeFromPoint(x, y);
      return r ? { node: r.startContainer, offset: r.startOffset } : null;
    }
    return null;
  }
  function charBox(node, i) {
    var r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + 1);
    return r.getBoundingClientRect();
  }
  function cellFromText(x, y) {
    var at = caretAt(x, y);
    if (!at || at.node.nodeType !== 3 || !term.contains(at.node)) return null;
    var node = at.node, i = at.offset, text = node.data;
    if (node.parentNode && node.parentNode.classList && node.parentNode.classList.contains("cursor")) return null;
    if (i > 0) {                                   // the caret sits between two characters
      var before = charBox(node, i - 1);
      if (i >= text.length || x < before.right) i -= 1;
    }
    if (i >= text.length || text[i] === "\n") return null;
    var row = 0, col = 0, walk = document.createTreeWalker(term, NodeFilter.SHOW_TEXT), n;
    while ((n = walk.nextNode())) {
      var wide = n.parentNode && n.parentNode.classList && n.parentNode.classList.contains("w");
      var upto = n === node ? i : n.data.length;
      for (var k = 0; k < upto; k++) {
        if (n.data[k] === "\n") { row += 1; col = 0; } else col += wide ? 2 : 1;
      }
      if (n === node) break;
    }
    var box = charBox(node, i);                    // the point must be on the character's line
    if (y < box.top - 2 || y > box.bottom + 2) return null;
    return [col, row];
  }
  function cell(e) {
    var c = null;
    try { c = cellFromText(e.clientX, e.clientY); } catch (err) { c = null; }
    if (!c) {
      var r = term.getBoundingClientRect(), st = getComputedStyle(term);
      var lineH = (term.clientHeight - parseFloat(st.paddingTop) - parseFloat(st.paddingBottom)) / rows || fontPx;
      c = [Math.floor((e.clientX - r.left - parseFloat(st.paddingLeft)) / (charW * fontPx)),
           Math.floor((e.clientY - r.top - parseFloat(st.paddingTop)) / lineH)];
    }
    return [Math.max(0, Math.min(cols - 1, c[0])), Math.max(0, Math.min(rows - 1, c[1]))];
  }
  var BUTTONS = ["left", "middle", "right"];
  // Pointer events: one path for a mouse, a finger and a pen. A first mouse click only focuses
  // the terminal (so keys reach it); a finger acts at once, as phones have no keys to aim.
  var downId = null;
  term.addEventListener("pointerdown", function (e) {
    var touch = e.pointerType !== "mouse";
    if (document.activeElement !== term) {
      term.focus({ preventScroll: true });
      if (!touch) { e.preventDefault(); mouseDown = null; return; }
    }
    if (!bridge || !current) return;
    var c = cell(e); mouseDown = touch ? "left" : (BUTTONS[e.button] || "left"); downId = e.pointerId;
    try { term.setPointerCapture(e.pointerId); } catch (err) { /* not every browser */ }
    bridge.mouse(c[0], c[1], mouseDown, "press"); e.preventDefault();
  });
  function letGo(e) {
    if (!mouseDown || e.pointerId !== downId || !bridge || !current) { mouseDown = null; downId = null; return; }
    var c = cell(e); bridge.mouse(c[0], c[1], mouseDown, "release"); mouseDown = null; downId = null;
  }
  term.addEventListener("pointerup", letGo);
  term.addEventListener("pointercancel", letGo);
  window.addEventListener("pointerup", function (e) { if (e.pointerId === downId) letGo(e); });
  term.addEventListener("pointermove", function (e) {
    if (!bridge || !current) return;
    if (e.pointerType !== "mouse" && !mouseDown) return;      // a finger only moves things while down
    var now = performance.now(); if (now - lastMove < 30) return; lastMove = now;
    var c = cell(e); bridge.mouse(c[0], c[1], mouseDown || "none", mouseDown ? "drag" : "move");
  });
  term.addEventListener("wheel", function (e) {
    if (!bridge || !current) return;
    e.preventDefault(); var c = cell(e); bridge.mouse(c[0], c[1], "none", e.deltaY < 0 ? "scroll_up" : "scroll_down");
  }, { passive: false });
  term.addEventListener("contextmenu", function (e) { if (current) e.preventDefault(); });

  // ---------------------------------------------------------------------------- code
  if (code && examples) {
    var EX = CFG.examples || [];
    examples.innerHTML = EX.map(function (x, i) { return '<option value="' + i + '">' + escapeHtml(x.label) + "</option>"; }).join("");
    function pick(i) { code.value = EX[i] ? EX[i].code : ""; }
    examples.addEventListener("change", function () { pick(+examples.value); });
    pick(0);
    code.addEventListener("keydown", function (e) {
      if (e.key === "Tab" && !e.shiftKey) {
        e.preventDefault(); var s = code.selectionStart, t = code.selectionEnd;
        code.value = code.value.slice(0, s) + "    " + code.value.slice(t); code.selectionStart = code.selectionEnd = s + 4;
      } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); runCode(); }
    });
    var run = document.getElementById("run-code");
    if (run) run.addEventListener("click", runCode);
  }

  // ---------------------------------------------------------------------------- start
  measure(); fit();
  bootScreen(["<b>hearthglyph</b> in your browser", "",
              "  Pick something on the left to start it here.",
              "  It's the real package, running in Python compiled to WebAssembly:",
              "  the same code as on your computer, drawn into this page."]);
  var first = location.hash.slice(1);
  if (first && (CFG.demos || []).some(function (d) { return d.id === first; })) startDemo(first);
  var go = document.getElementById("boot");
  if (go) go.addEventListener("click", function () { startDemo((CFG.demos || [])[0].id); });
})();
