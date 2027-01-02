// What Vision adds to a page it shows in the live preview (vision/preview.py puts it first in the document).
// It keeps the page working at the preview's address, says where the page is and what went wrong in it, and
// lets the user point at an element: what they picked goes to the chat beside it. It never changes the page.
(function (C) {
  "use strict";
  if (window.__visionPreview) return;
  window.__visionPreview = true;
  var here = window.location;

  // ---------------------------------------------------------------- the page's cookies, where the browser won't keep them
  // The desktop app's window on macOS and Linux isn't a website, so this frame is another site's frame in it, and
  // the browser refuses such a frame the cookies a site sets. The preview keeps them itself there (vision/preview.py
  // Jar) and sends them with every request; this gives the page its document.cookie back, from the same jar.
  if (/\.localhost$/.test(here.hostname) && !/\.tauri\.localhost$/.test(here.hostname)) {
    try {
      var jar = function (method, body) {
        try {
          var x = new XMLHttpRequest();
          x.open(method, "/__vision_preview__/cookies?at=" + encodeURIComponent(here.pathname), false);
          x.send(body == null ? null : String(body));
          return x.status === 200 ? x.responseText : "";
        } catch (e) { return ""; }
      };
      Object.defineProperty(document, "cookie", {
        configurable: true, enumerable: true,
        get: function () { return jar("GET"); },
        set: function (value) { jar("POST", value); },
      });
    } catch (e) { /* the page keeps what the browser gives it */ }
  }

  // ---------------------------------------------------------------- the page's own requests
  // A page written for http://localhost:5173 that asks another port of that computer (its API, a socket) is
  // sent there through the preview: the browser's localhost may be another computer, and the API only knows
  // the page by the address it was written for.
  function loopback(h) {
    return h === "localhost" || h === "127.0.0.1" || h === "[::1]" || h === "0.0.0.0" || /\.localhost$/.test(h);
  }
  function reroute(raw, socket) {
    var u;
    try { u = new URL(String(raw), document.baseURI); } catch (e) { return raw; }
    var plain = u.protocol === "http:" || u.protocol === "ws:";
    if (!plain || !loopback(u.hostname) || u.host === here.host) return raw;
    var port = u.port || "80";
    var scheme = socket ? (here.protocol === "https:" ? "wss:" : "ws:") : here.protocol;
    var via = String(C.port) === port ? "" : "/__vision_preview__/port/" + port;
    return scheme + "//" + here.host + via + u.pathname + u.search + u.hash;
  }
  var hot = false;  // the page keeps a line open to its server: it refreshes itself when a file changes
  try {
    var nativeFetch = window.fetch;
    if (nativeFetch) {
      window.fetch = function (input, init) {
        try {
          if (typeof input === "string" || input instanceof URL) input = reroute(input);
          else if (input && input.url) { var to = reroute(input.url); if (to !== input.url) input = new Request(to, input); }
        } catch (e) { /* as the page asked */ }
        return nativeFetch.call(this, input, init);
      };
    }
    var open = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url) {
      var args = Array.prototype.slice.call(arguments);
      try { args[1] = reroute(url); } catch (e) { /* as the page asked */ }
      return open.apply(this, args);
    };
    ["WebSocket", "EventSource"].forEach(function (name) {
      var Native = window[name];
      if (!Native) return;
      window[name] = new Proxy(Native, {
        construct: function (target, args, newTarget) {
          try { args[0] = reroute(args[0], name === "WebSocket"); } catch (e) { /* as the page asked */ }
          if (String(args[0]).indexOf("/__vision_preview__/live") < 0) hot = true;
          return Reflect.construct(target, args, newTarget);
        },
      });
    });
  } catch (e) { /* a page that froze these keeps its own */ }

  // ---------------------------------------------------------------- a folder shown as it is: files change, the page follows
  if (C.live) {
    var swapStyles = function () {
      var links = document.querySelectorAll('link[rel~="stylesheet"][href]');
      Array.prototype.forEach.call(links, function (link) {
        try {
          var u = new URL(link.href);
          if (u.host !== here.host) return;
          u.searchParams.set("__vision", String(Date.now()));
          link.href = u.href;
        } catch (e) { /* not one of the folder's */ }
      });
    };
    var follow = function () {
      var line;
      try { line = new WebSocket((here.protocol === "https:" ? "wss://" : "ws://") + here.host + "/__vision_preview__/live"); } catch (e) { return; }
      line.onmessage = function (e) {
        var changed = [];
        try { changed = JSON.parse(e.data).changed || []; } catch (x) { /* anything else means look again */ }
        if (changed.length && changed.every(function (p) { return /\.css$/i.test(p); })) swapStyles();
        else here.reload();
      };
      line.onclose = function () { setTimeout(follow, 1500); };
    };
    follow();
  }

  // ---------------------------------------------------------------- the rest is for the frame Vision holds
  var host;
  try {
    host = window.parent;
    if (!host || host === window || host !== window.top) return;  // opened on its own, or a frame of the page's
  } catch (e) { return; }
  function say(type, more) {
    var m = more || {};
    m.vision = "preview";
    m.type = type;
    m.id = C.id;
    try { host.postMessage(m, "*"); } catch (e) { /* it went away */ }
  }
  function clip(s, n) {
    s = String(s == null ? "" : s).replace(/\s+/g, " ").trim();
    return s.length > n ? s.slice(0, n - 1) + "\u2026" : s;
  }

  // where the page is
  function page() { say("page", { path: here.pathname + here.search + here.hash, title: document.title || "", hot: hot }); }
  ["pushState", "replaceState"].forEach(function (name) {
    var native = history[name];
    history[name] = function () {
      var out = native.apply(this, arguments);
      setTimeout(page, 0);
      return out;
    };
  });
  window.addEventListener("popstate", page);
  window.addEventListener("hashchange", page);
  window.addEventListener("DOMContentLoaded", page);
  window.addEventListener("load", function () { page(); setTimeout(page, 1200); });
  page();

  // what went wrong in it
  var said = 0;
  function wrong(text) {
    if (said++ < 40) say("error", { text: clip(text, 400), path: here.pathname });
  }
  function place(file) {
    try { var u = new URL(file, here.href); return u.host === here.host ? u.pathname.replace(/^\/@fs/, "") : file; } catch (e) { return file; }
  }
  window.addEventListener("error", function (e) {
    var t = e.target;
    if (t && t !== window && t.tagName) {
      var src = t.currentSrc || t.src || t.href || "";
      if (src) wrong("Couldn't load " + place(src) + " (" + t.tagName.toLowerCase() + ")");
      return;
    }
    wrong((e.message || "Script error") + (e.filename ? " at " + place(e.filename) + ":" + e.lineno : ""));
  }, true);
  window.addEventListener("unhandledrejection", function (e) {
    var r = e.reason;
    wrong("Unhandled rejection: " + (r && (r.stack ? String(r.stack).split("\n").slice(0, 2).join(" ") : r.message) || String(r)));
  });
  try {
    var nativeError = console.error;
    console.error = function () {
      try {
        wrong(Array.prototype.map.call(arguments, function (a) {
          if (a instanceof Error) return a.message;
          if (typeof a === "object") { try { return JSON.stringify(a); } catch (x) { return String(a); } }
          return String(a);
        }).join(" "));
      } catch (x) { /* never the page's problem */ }
      return nativeError.apply(this, arguments);
    };
  } catch (e) { /* kept as it was */ }

  // ---------------------------------------------------------------- what an element is, in words a model can find it by
  function classesOf(el) { return (el.getAttribute && el.getAttribute("class") || "").trim(); }
  function unique(sel) { try { return document.querySelectorAll(sel).length === 1; } catch (e) { return false; } }
  function esc(s) { return window.CSS && CSS.escape ? CSS.escape(s) : String(s).replace(/[^\w-]/g, "\\$&"); }
  function selectorOf(el) {
    var parts = [];
    for (var n = el; n && n.nodeType === 1 && n !== document.documentElement; n = n.parentElement) {
      if (n.id && unique("#" + esc(n.id))) { parts.unshift("#" + esc(n.id)); break; }
      var s = n.tagName.toLowerCase();
      var names = classesOf(n).split(/\s+/).filter(function (c) { return c && c.length < 40 && !/[:\[\]\/@!]/.test(c); }).slice(0, 2);
      if (names.length) s += "." + names.map(esc).join(".");
      var twins = n.parentElement ? Array.prototype.filter.call(n.parentElement.children, function (c) { return c.tagName === n.tagName; }) : [];
      if (twins.length > 1) s += ":nth-of-type(" + (twins.indexOf(n) + 1) + ")";
      parts.unshift(s);
      if (n === document.body || unique(parts.join(" > "))) break;
    }
    return parts.join(" > ");
  }
  function stylesOf(el) {
    var cs = getComputedStyle(el), out = [];
    out.push("font " + cs.fontSize + "/" + cs.fontWeight + " " + clip((cs.fontFamily || "").split(",")[0].replace(/["']/g, ""), 30));
    out.push("color " + cs.color);
    if (cs.backgroundColor && cs.backgroundColor !== "rgba(0, 0, 0, 0)" && cs.backgroundColor !== "transparent") out.push("background " + cs.backgroundColor);
    if (cs.padding && cs.padding !== "0px") out.push("padding " + cs.padding);
    if (cs.margin && cs.margin !== "0px") out.push("margin " + cs.margin);
    if (cs.borderRadius && cs.borderRadius !== "0px") out.push("radius " + cs.borderRadius);
    if (cs.display !== "block" && cs.display !== "inline") out.push("display " + cs.display);
    return out.join("; ");
  }
  function attrsOf(el) {
    var out = [];
    ["href", "src", "alt", "placeholder", "aria-label", "role", "name", "type", "title", "data-testid"].forEach(function (a) {
      var v = el.getAttribute(a);
      if (v) out.push(a + "=" + JSON.stringify(clip(v, 80)));
    });
    return out.join(" ");
  }
  function htmlOf(el) {
    var copy = el.cloneNode(false), inner = clip(el.textContent, 120);
    var tag = copy.outerHTML, cut = tag.lastIndexOf("</");
    if (cut < 0) return clip(tag, 500);
    var kids = el.children.length;
    return clip(tag.slice(0, cut), 380) + (kids ? "\u2026" + kids + " element" + (kids > 1 ? "s" : "") + "\u2026" : inner) + tag.slice(cut);
  }
  function tidy(file) {
    if (!file) return "";
    file = place(String(file)).split("?")[0];
    var at = file.search(/\/(src|app|pages|components|lib|routes)\//);  // a whole disk path says no more than its end
    return at > 0 ? file.slice(at + 1) : file.replace(/^\//, "");
  }
  function nameOf(type) {
    if (!type) return "";
    if (typeof type === "function") return type.displayName || type.name || "";
    if (typeof type === "object") return type.displayName || nameOf(type.render) || nameOf(type.type) || "";
    return "";
  }
  /** The component that drew it and the file it is written in, where the page's framework says (in development they do). */
  function sourceOf(el) {
    var names = [], file = "", line = 0, n, key;
    try {  // what build plugins write on the element itself
      for (n = el; n && n.nodeType === 1 && !file; n = n.parentElement) {
        var a = n.getAttribute("data-astro-source-file");
        if (a) { file = a; line = parseInt((n.getAttribute("data-astro-source-loc") || "").split(":")[0], 10) || 0; break; }
        a = n.getAttribute("data-inspector-relative-path");
        if (a) { file = a; line = parseInt(n.getAttribute("data-inspector-line") || "", 10) || 0; break; }
        a = n.getAttribute("data-v-inspector") || n.getAttribute("data-source-loc") || n.getAttribute("data-source") || n.getAttribute("data-loc");
        if (a && /\.\w+(:\d+)/.test(a)) { var m = a.match(/^(.*?):(\d+)/); file = m[1]; line = +m[2]; break; }
      }
    } catch (e) { /* none */ }
    try {  // React
      for (key in el) if (key.indexOf("__reactFiber$") === 0 || key.indexOf("__reactInternalInstance$") === 0) break; else key = "";
      for (var f = key ? el[key] : null, depth = 0; f && depth < 60; f = f.return, depth++) {
        var ds = f._debugSource;
        if (!file && ds && ds.fileName) { file = ds.fileName; line = ds.lineNumber || 0; }
        if (!file && f._debugStack && f._debugStack.stack) {
          var hit = String(f._debugStack.stack).split("\n").slice(1).filter(function (l) { return !/node_modules|react-dom|react\.development|jsx-dev-runtime|chunk-/.test(l); })[0];
          var where = hit && hit.match(/(https?:\/\/[^\s)]+?):(\d+):\d+\)?$/);
          if (where) file = where[1];  // its line is of the built file, not the one written: left out
        }
        var name = typeof f.type === "string" ? "" : nameOf(f.type);
        if (name && names.indexOf(name) < 0 && names.length < 4) names.push(name);
      }
    } catch (e) { /* not React */ }
    try {  // Vue
      for (n = el; n && !names.length; n = n.parentElement) {
        var vc = n.__vueParentComponent;
        for (; vc && names.length < 4; vc = vc.parent) {
          var vt = vc.type || {};
          if (!file && vt.__file) file = vt.__file;
          var vn = vt.__name || vt.name || (vt.__file ? String(vt.__file).split(/[\\/]/).pop().replace(/\.\w+$/, "") : "");
          if (vn && names.indexOf(vn) < 0) names.push(vn);
        }
        var v2 = n.__vue__;
        if (v2 && v2.$options) {
          if (!file && v2.$options.__file) file = v2.$options.__file;
          if (v2.$options.name) names.push(v2.$options.name);
        }
      }
    } catch (e) { /* not Vue */ }
    try {  // Svelte
      for (n = el; n && !file; n = n.parentElement) {
        var meta = n.__svelte_meta;
        if (meta && meta.loc && meta.loc.file) { file = meta.loc.file; line = meta.loc.line || 0; }
      }
    } catch (e) { /* not Svelte */ }
    try {  // Angular
      if (!names.length && window.ng && window.ng.getOwningComponent) {
        var owner = window.ng.getOwningComponent(el);
        if (owner && owner.constructor && owner.constructor.name) names.push(owner.constructor.name.replace(/^_/, ""));
      }
    } catch (e) { /* not Angular */ }
    file = tidy(file);
    return { component: names.join(" < "), source: file ? file + (line ? ":" + line : "") : "" };
  }
  function labelOf(el) {
    var s = el.tagName.toLowerCase(), first = classesOf(el).split(/\s+/)[0];
    if (el.id) s += "#" + el.id;
    else if (first && first.length < 32) s += "." + first;
    return s;
  }
  function describe(el) {
    var r = el.getBoundingClientRect(), from = sourceOf(el);
    var own = clip(Array.prototype.filter.call(el.childNodes, function (c) { return c.nodeType === 3; }).map(function (c) { return c.nodeValue; }).join(" "), 160);
    return {
      label: labelOf(el), tag: el.tagName.toLowerCase(), selector: selectorOf(el),
      text: own || clip(el.innerText != null ? el.innerText : el.textContent, 160),
      classes: clip(classesOf(el), 240), attrs: attrsOf(el), html: htmlOf(el),
      size: Math.round(r.width) + "\u00d7" + Math.round(r.height), styles: stylesOf(el),
      component: from.component, source: from.source,
      page: here.pathname + here.search + here.hash, window: window.innerWidth + "\u00d7" + window.innerHeight,
    };
  }

  // ---------------------------------------------------------------- pointing at one
  var root = null, shade = null, frame = null, tip = null, marks = [], picking = false, under = null, ticking = false;
  function box(css) {
    var d = document.createElement("div");
    d.style.cssText = css;
    return d;
  }
  function build() {
    if (root) return;
    var holder = document.createElement("vision-preview");
    holder.style.cssText = "all: initial; position: fixed; inset: 0; z-index: 2147483647; pointer-events: none;";
    root = holder.attachShadow({ mode: "closed" });
    shade = box("position: fixed; inset: 0; cursor: crosshair; pointer-events: auto; display: none;");
    frame = box("position: fixed; display: none; pointer-events: none; box-sizing: border-box; border: 2px solid #7c6cff; background: rgba(124, 108, 255, 0.14); border-radius: 3px; transition: all 60ms ease-out;");
    tip = box("position: fixed; display: none; pointer-events: none; font: 500 11px/1.5 ui-sans-serif, system-ui, sans-serif; color: #fff; background: #5b4be0; padding: 1px 7px; border-radius: 4px; white-space: nowrap; max-width: 70vw; overflow: hidden; text-overflow: ellipsis; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25);");
    root.appendChild(shade);
    root.appendChild(frame);
    root.appendChild(tip);
    (document.body || document.documentElement).appendChild(holder);
    shade.addEventListener("mousemove", function (e) { aim(e.clientX, e.clientY); });
    shade.addEventListener("mouseleave", function () { under = null; draw(); });
    shade.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      aim(e.clientX, e.clientY);
      if (under) take(under, e.shiftKey);
    });
    shade.addEventListener("contextmenu", function (e) { e.preventDefault(); setPicking(false, true); });
  }
  function aim(x, y) {
    var all = document.elementsFromPoint(x, y), found = null;
    for (var i = 0; i < all.length; i++) {
      if (all[i].tagName !== "VISION-PREVIEW") { found = all[i]; break; }
    }
    if (found === document.documentElement) found = document.body || found;
    if (found !== under) { under = found; draw(); }
  }
  function put(el, r) {
    el.style.left = r.left + "px";
    el.style.top = r.top + "px";
    el.style.width = r.width + "px";
    el.style.height = r.height + "px";
  }
  function draw() {
    if (!root) return;
    if (picking && under && under.isConnected) {
      var r = under.getBoundingClientRect();
      frame.style.display = "block";
      put(frame, r);
      tip.textContent = labelOf(under) + "  " + Math.round(r.width) + " \u00d7 " + Math.round(r.height);
      tip.style.display = "block";
      tip.style.left = Math.max(4, Math.min(r.left, window.innerWidth - 240)) + "px";
      tip.style.top = (r.top > 26 ? r.top - 24 : Math.min(r.bottom + 4, window.innerHeight - 24)) + "px";
    } else {
      frame.style.display = "none";
      tip.style.display = "none";
    }
    marks = marks.filter(function (m) {
      if (m.el.isConnected) { put(m.box, m.el.getBoundingClientRect()); return true; }
      m.box.remove();
      return false;
    });
  }
  function tick() {
    if (!picking && !marks.length) { ticking = false; return; }
    draw();
    requestAnimationFrame(tick);
  }
  function watch() { if (!ticking) { ticking = true; requestAnimationFrame(tick); } }
  function setPicking(on, tell) {
    build();
    picking = on;
    shade.style.display = on ? "block" : "none";
    if (!on) under = null;
    draw();
    watch();
    if (tell) say("picking", { on: on });
  }
  function clear() {
    marks.forEach(function (m) { m.box.remove(); });
    marks = [];
  }
  function take(el, more) {
    if (!more) clear();
    var mark = box("position: fixed; pointer-events: none; box-sizing: border-box; border: 2px solid #7c6cff; border-radius: 3px; box-shadow: 0 0 0 3px rgba(124, 108, 255, 0.25);");
    var n = marks.length + 1;
    var badge = box("position: absolute; top: -10px; left: -10px; min-width: 18px; height: 18px; border-radius: 9px; background: #5b4be0; color: #fff; font: 600 11px/18px ui-sans-serif, system-ui, sans-serif; text-align: center;");
    badge.textContent = String(n);
    mark.appendChild(badge);
    root.appendChild(mark);
    marks.push({ el: el, box: mark });
    var what;
    try { what = describe(el); } catch (e) { what = { label: labelOf(el), tag: el.tagName.toLowerCase(), selector: "", text: "", page: here.pathname }; }
    what.n = n;
    say("picked", { element: what, more: !!more });
    if (!more) setPicking(false, true);
    else draw();
  }
  window.addEventListener("keydown", function (e) {
    if (picking && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setPicking(false, true); }
  }, true);
  window.addEventListener("message", function (e) {
    var m = e.data;
    if (e.source !== host || !m || m.vision !== "preview-host") return;
    switch (m.do) {
      case "pick": setPicking(!!m.on, false); break;
      case "clear": clear(); draw(); break;
      case "reload": here.reload(); break;
      case "back": history.back(); break;
      case "forward": history.forward(); break;
      case "go": if (typeof m.path === "string" && m.path.charAt(0) === "/" && m.path.charAt(1) !== "/") here.assign(m.path); break;
      case "ask": page(); break;
    }
  });
  say("ready", { path: here.pathname + here.search + here.hash, title: document.title || "", hot: hot });
})(/*CONFIG*/{});
