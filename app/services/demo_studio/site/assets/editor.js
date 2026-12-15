/* Prospect Studio: visual editing in the editor preview (stage 10).
   Loaded only into the editable preview (html.ps-visual inside the editor's iframe):
   never into the client mode, the client link or the ZIP export.

   The page stays isolated (sandbox without allow-same-origin): it only tells the editor
   what the user did (postMessage) and the editor changes its model (site_spec), then
   renders the preview again. Texts are edited as plain text (contenteditable
   "plaintext-only", pasted HTML becomes text); the value sent is textContent / innerText,
   never HTML. Messages:
     to the editor:  ps:select {id, path?, kind?}, ps:deselect, ps:editstart {path, value},
                     ps:input {path, value}, ps:commit {path, value}, ps:cancel {path},
                     ps:image {path}, ps:placeholder {id, key, kind, path?, list?}
     from the editor: ps:highlight {id} (selected section), ps:focusPath {path},
                     ps:stopEdit */
(function () {
  "use strict";
  var doc = document.documentElement;
  if (!doc.classList.contains("ps-visual") || window.parent === window) { return; }

  var PATH = /^[a-z0-9-]{1,40}:[a-z0-9_.]{1,80}$/;
  var TIPS = {
    edit: "Клік — редагувати текст",
    action: "Клік — текст і посилання кнопки",
    img: "Клік — замінити фото",
    image: "Клік — вибрати фото",
    "image-add": "Клік — додати фото",
    field: "Клік — заповнити в панелі",
    list: "Клік — відкрити список у панелі",
    business: "Клік — дані бізнесу"
  };
  var editing = null;
  var selected = null;
  var hoverSection = null;
  var hoverEl = null;
  var focused = [];

  function post(message) {
    message.source = "ps-demo";
    try { window.parent.postMessage(message, "*"); } catch (e) { /* editor closed */ }
  }

  function closest(node, selector) {
    var el = node && node.nodeType === 1 ? node : node && node.parentElement;
    return el && el.closest ? el.closest(selector) : null;
  }

  function sectionById(id) {
    if (typeof id !== "string" || !/^[a-z0-9-]{1,40}$/.test(id)) { return null; }
    return document.querySelector("[data-ps-section='" + id + "']");
  }

  // ---------- selection chip and hover tip ----------
  var chip = document.createElement("div");
  chip.className = "ps-chip";
  chip.hidden = true;
  var chipLabel = document.createElement("span");
  chipLabel.className = "ps-chip__label";
  var chipClose = document.createElement("button");
  chipClose.type = "button";
  chipClose.textContent = "×";
  chipClose.title = "Зняти виділення (Esc)";
  chipClose.setAttribute("aria-label", "Зняти виділення");
  chip.appendChild(chipLabel);
  chip.appendChild(chipClose);
  var tip = document.createElement("div");
  tip.className = "ps-tip";
  tip.setAttribute("aria-hidden", "true");
  document.body.appendChild(chip);
  document.body.appendChild(tip);

  function headerBottom() {
    var header = document.querySelector("[data-header]");
    if (!header) { return 0; }
    var style = window.getComputedStyle(header);
    if (style.position !== "sticky" && style.position !== "fixed") { return 0; }
    var rect = header.getBoundingClientRect();
    return rect.bottom > 0 ? rect.bottom : 0;
  }

  var placing = false;
  function placeChip() {
    if (placing) { return; }
    placing = true;
    window.requestAnimationFrame(function () {
      placing = false;
      if (!selected || !document.body.contains(selected)) { chip.hidden = true; return; }
      var rect = selected.getBoundingClientRect();
      var top = Math.max(rect.top + 8, headerBottom() + 8);
      if (rect.bottom - 36 < top || rect.top > window.innerHeight - 30) { chip.hidden = true; return; }
      chip.hidden = false;
      chip.style.transform = "translate(" + Math.round(Math.max(8, rect.left + 8)) + "px," + Math.round(top) + "px)";
    });
  }
  window.addEventListener("scroll", placeChip, { passive: true });
  window.addEventListener("resize", placeChip);

  function setSelected(section) {
    if (selected === section) { placeChip(); return; }
    if (selected) { selected.classList.remove("ps-hl"); }
    selected = section;
    if (section) {
      section.classList.add("ps-hl");
      chipLabel.textContent = section.getAttribute("data-ps-label") || section.getAttribute("aria-label") || "";
    }
    placeChip();
  }

  function deselect(notify) {
    setSelected(null);
    if (notify) { post({ type: "ps:deselect" }); }
  }

  chipClose.addEventListener("click", function (event) {
    event.preventDefault();
    event.stopPropagation();
    deselect(true);
  });

  function setFocus(path) {
    focused.forEach(function (el) { el.classList.remove("ps-focus"); });
    focused = [];
    if (typeof path !== "string" || !PATH.test(path)) { return; }
    var selector = ["data-ps-edit", "data-ps-img", "data-ps-action", "data-ps-path", "data-ps-list"]
      .map(function (name) { return "[" + name + "='" + path + "']"; }).join(",");
    focused = Array.prototype.slice.call(document.querySelectorAll(selector));
    focused.forEach(function (el) { el.classList.add("ps-focus"); });
    var first = focused[0];
    if (first) {
      var rect = first.getBoundingClientRect();
      if (rect.bottom < headerBottom() + 10 || rect.top > window.innerHeight - 10) {
        first.scrollIntoView({ block: "center", behavior: "smooth" });
      }
    }
  }

  function hoverKind(el) {
    if (el.hasAttribute("data-ps-edit")) { return closest(el, "[data-ps-action]") ? "action" : "edit"; }
    if (el.hasAttribute("data-ps-action")) { return "action"; }
    if (el.hasAttribute("data-ps-img") && !el.hasAttribute("data-ps-ph")) { return "img"; }
    return el.getAttribute("data-ps-ph") || "";
  }

  document.addEventListener("mouseover", function (event) {
    var section = closest(event.target, "[data-ps-section]");
    if (section !== hoverSection) {
      if (hoverSection) { hoverSection.classList.remove("ps-hov"); }
      hoverSection = section;
      if (section) { section.classList.add("ps-hov"); }
    }
    var el = closest(event.target, "[data-ps-edit],[data-ps-action],[data-ps-img],[data-ps-ph]");
    if (el !== hoverEl) {
      if (hoverEl) { hoverEl.classList.remove("ps-hov-el"); }
      hoverEl = el;
      if (el && !el.hasAttribute("data-ps-editing")) { el.classList.add("ps-hov-el"); }
    }
    var text = el && !editing ? TIPS[hoverKind(el)] : "";
    tip.textContent = text || "";
    tip.classList.toggle("is-on", Boolean(text));
  });
  document.addEventListener("mousemove", function (event) {
    if (!tip.classList.contains("is-on")) { return; }
    var x = Math.min(event.clientX + 14, window.innerWidth - tip.offsetWidth - 6);
    var y = event.clientY + 18 > window.innerHeight - 30 ? event.clientY - 30 : event.clientY + 18;
    tip.style.transform = "translate(" + Math.max(6, Math.round(x)) + "px," + Math.round(y) + "px)";
  }, { passive: true });
  document.addEventListener("mouseleave", function () { tip.classList.remove("is-on"); });

  // ---------- inline text editing ----------
  function readValue(state) {
    var raw = state.multi ? state.el.innerText : state.el.textContent;
    var value = String(raw || "").replace(/\u00a0/g, " ").replace(/\r\n?/g, "\n");
    if (!state.multi) { value = value.replace(/\s*\n\s*/g, " "); }
    value = value.replace(/^\s+|\s+$/g, "");
    return value.length > state.max ? value.slice(0, state.max) : value;
  }

  function caretAt(el, event) {
    var range = null;
    if (event && document.caretRangeFromPoint) {
      range = document.caretRangeFromPoint(event.clientX, event.clientY);
    } else if (event && document.caretPositionFromPoint) {
      var pos = document.caretPositionFromPoint(event.clientX, event.clientY);
      if (pos) { range = document.createRange(); range.setStart(pos.offsetNode, pos.offset); }
    }
    if (!range || !el.contains(range.startContainer)) {
      range = document.createRange();
      range.selectNodeContents(el);
      range.collapse(false);
    }
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function startEdit(el, event) {
    var path = el.getAttribute("data-ps-edit");
    if (!PATH.test(path || "")) { return; }
    if (editing && editing.el === el) { return; }
    if (editing) { commit(); }
    var multi = el.hasAttribute("data-ps-multi");
    var state = {
      el: el, path: path, multi: multi,
      max: Math.max(1, Math.min(5000, parseInt(el.getAttribute("data-ps-max"), 10) || 200)),
      nodes: Array.prototype.slice.call(el.childNodes), timer: 0, link: closest(el, "a")
    };
    var text = multi ? String(el.innerText || "") : String(el.textContent || "").replace(/\s+/g, " ");
    text = text.replace(/^\s+|\s+$/g, "");
    state.start = text.length > state.max ? text.slice(0, state.max) : text;
    // Nested markup (word spans of a title, paragraphs of a text) becomes plain text while
    // editing; the next render brings the design's markup back. The original nodes are kept
    // aside untouched, so a cancelled edit puts them back as they were.
    el.textContent = el.children.length ? text : String(el.textContent || "");
    el.setAttribute("data-ps-editing", "");
    el.setAttribute("data-ps-empty", "Введіть текст");
    el.classList.remove("ps-hov-el");
    try { el.contentEditable = "plaintext-only"; } catch (e) { /* older browser */ }
    if (el.contentEditable !== "plaintext-only") { el.contentEditable = "true"; }
    el.spellcheck = true;
    if (state.link) { state.link.setAttribute("draggable", "false"); }
    editing = state;
    tip.classList.remove("is-on");
    el.focus({ preventScroll: true });
    caretAt(el, event);
    post({ type: "ps:editstart", path: path, value: state.start });
  }

  // The original nodes come back as they are: re-parsing saved markup would drop the inline
  // styles the runtime set on them (the page's CSP does not allow style attributes).
  function restore(state) {
    while (state.el.firstChild) { state.el.removeChild(state.el.firstChild); }
    for (var i = 0; i < state.nodes.length; i += 1) { state.el.appendChild(state.nodes[i]); }
  }

  function finish(state) {
    var el = state.el;
    window.clearTimeout(state.timer);
    el.removeAttribute("contenteditable");
    el.removeAttribute("data-ps-editing");
    el.removeAttribute("data-ps-empty");
    if (state.link) { state.link.removeAttribute("draggable"); }
  }

  function commit() {
    if (!editing) { return; }
    var state = editing;
    editing = null;
    var value = readValue(state);
    finish(state);
    if (value === state.start) {
      restore(state);
      post({ type: "ps:cancel", path: state.path });
      return;
    }
    post({ type: "ps:commit", path: state.path, value: value });
  }

  function cancel() {
    if (!editing) { return; }
    var state = editing;
    editing = null;
    finish(state);
    restore(state);
    post({ type: "ps:cancel", path: state.path });
  }

  document.addEventListener("input", function (event) {
    if (!editing || !editing.el.contains(event.target)) { return; }
    var state = editing;
    var raw = state.multi ? state.el.innerText : state.el.textContent;
    if (String(raw || "").length > state.max) {
      state.el.textContent = String(raw).slice(0, state.max);
      caretAt(state.el, null);
    }
    window.clearTimeout(state.timer);
    state.timer = window.setTimeout(function () {
      if (editing === state) { post({ type: "ps:input", path: state.path, value: readValue(state) }); }
    }, 250);
  });

  document.addEventListener("keydown", function (event) {
    if (editing && editing.el.contains(event.target)) {
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); cancel(); return; }
      if (event.key === "Enter" && (!editing.multi || event.ctrlKey || event.metaKey)) {
        event.preventDefault(); commit(); return;
      }
      if ((event.ctrlKey || event.metaKey) && !event.altKey && (event.key || "").toLowerCase() === "s") {
        event.preventDefault(); commit(); post({ type: "ps:key", key: "save" }); return;
      }
      if (event.key === "Tab") { commit(); }
      return;
    }
    if (event.key === "Escape" && selected && !doc.classList.contains("nav-open")) { deselect(true); }
  }, true);

  document.addEventListener("focusout", function (event) {
    if (editing && event.target === editing.el) { commit(); }
  });

  document.addEventListener("paste", function (event) {
    if (!editing || !editing.el.contains(event.target)) { return; }
    var data = event.clipboardData && event.clipboardData.getData("text/plain");
    event.preventDefault();
    if (data) { document.execCommand("insertText", false, editing.multi ? data : data.replace(/\s*\n\s*/g, " ")); }
  });
  document.addEventListener("drop", function (event) {
    if (editing && editing.el.contains(event.target)) { event.preventDefault(); }
  });
  document.addEventListener("dragstart", function (event) {
    if (closest(event.target, "[data-ps-section] a, [data-ps-section] img")) { event.preventDefault(); }
  });

  // ---------- clicks ----------
  document.addEventListener("click", function (event) {
    var target = event.target;
    if (closest(target, ".ps-chip")) { return; }
    if (editing && editing.el.contains(target)) { event.preventDefault(); return; }
    if (editing) { commit(); }
    var section = closest(target, "[data-ps-section]");
    var edit = closest(target, "[data-ps-edit]");
    var action = closest(target, "[data-ps-action]");
    var image = closest(target, "[data-ps-img]");
    var holder = closest(target, "[data-ps-ph]");
    var link = closest(target, "a[href]");
    var id = section ? section.getAttribute("data-ps-section") : "";
    if (edit || action || image || holder) {
      event.preventDefault();
      event.stopPropagation();
      if (section) { setSelected(section); }
    }
    if (edit) {
      var actionPath = action ? action.getAttribute("data-ps-action") : "";
      post({ type: "ps:select", id: id, path: actionPath || edit.getAttribute("data-ps-edit"),
             kind: actionPath ? "action" : "text" });
      startEdit(edit, event);
      return;
    }
    if (action) {
      post({ type: "ps:select", id: id, path: action.getAttribute("data-ps-action"), kind: "action" });
      return;
    }
    if (holder) {
      post({ type: "ps:placeholder", id: id, kind: holder.getAttribute("data-ps-ph") || "",
             key: holder.getAttribute("data-ps-field") || "",
             path: holder.getAttribute("data-ps-path") || holder.getAttribute("data-ps-img") || "",
             list: holder.getAttribute("data-ps-list") || "" });
      return;
    }
    if (image) {
      post({ type: "ps:image", id: id, path: image.getAttribute("data-ps-img") });
      return;
    }
    // Links do not navigate inside the editor (in-page "#…" links still scroll).
    if (link && (link.getAttribute("href") || "").charAt(0) !== "#") { event.preventDefault(); }
    if (section) {
      setSelected(section);
      post({ type: "ps:select", id: id });
    }
  }, true);

  // ---------- messages from the editor ----------
  window.addEventListener("message", function (event) {
    if (event.source !== window.parent) { return; }
    var data = event.data;
    if (!data || typeof data !== "object" || typeof data.type !== "string") { return; }
    if (data.type === "ps:highlight") {
      if (!editing) { setSelected(sectionById(data.id)); }
    } else if (data.type === "ps:focusPath") {
      setFocus(data.path);
    } else if (data.type === "ps:stopEdit") {
      commit();
    }
  });
})();
