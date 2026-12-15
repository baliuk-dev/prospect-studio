/* Demo Studio editor (stage 10): paths of the visual editing layer.

   The preview names an editable value "<section id>:<path>", e.g. "hero:title",
   "services:items.2.title", "hero:primary.label", "gallery:images". Every path coming
   from the preview is resolved here against the catalog's field descriptors: only text
   fields, button labels, images and lists can be changed, values are plain strings cut
   to the field's max length (single-line fields lose line breaks). Anything else is
   refused (null / false). No DOM: runs in the browser (window.PSModel) and in Node. */
(function (root, factory) {
  "use strict";
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.PSModel = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const PATH = /^([a-z0-9-]{1,40}):([a-z0-9_.]{1,80})$/;
  const KEY = /^[a-z][a-z0-9_]{0,39}$/;
  const ACTION_LABEL_MAX = 40;

  function parse(text) {
    const match = PATH.exec(typeof text === "string" ? text : "");
    if (!match) return null;
    const parts = match[2].split(".");
    if (parts.some((part) => part === "")) return null;
    return { id: match[1], parts };
  }

  /* Where a path points: { section, container, key, kind, max, desc, list? } or null.
     kind: "text" | "textarea" | "label" (button text) | "image" | "list" | "action". */
  function resolve(spec, types, text) {
    const path = parse(text);
    if (!path || !spec || !Array.isArray(spec.sections)) return null;
    const section = spec.sections.find((s) => s && s.id === path.id);
    const type = section && types ? types[section.type] : null;
    if (!type || !section.content) return null;
    const [first, ...rest] = path.parts;
    if (!KEY.test(first)) return null;
    const desc = (type.fields || []).find((f) => f.key === first);
    if (!desc) return null;
    const content = section.content;
    if (!rest.length) {
      if (desc.kind === "text" || desc.kind === "textarea") {
        return { section, container: content, key: first, kind: desc.kind, max: desc.max_length || 200, desc };
      }
      if (desc.kind === "image" || desc.kind === "list" || desc.kind === "action") {
        return { section, container: content, key: first, kind: desc.kind, max: null, desc };
      }
      return null;
    }
    if (desc.kind === "action") {
      if (rest.length !== 1 || rest[0] !== "label") return null;
      const action = content[first];
      if (!action || typeof action !== "object") return null;
      return { section, container: action, key: "label", kind: "label", max: ACTION_LABEL_MAX, desc };
    }
    if (desc.kind !== "list" || rest.length !== 2 || !/^\d{1,3}$/.test(rest[0]) || !KEY.test(rest[1])) return null;
    const items = content[first];
    const index = Number(rest[0]);
    if (!Array.isArray(items) || index >= items.length || !items[index] || typeof items[index] !== "object") return null;
    const sub = (desc.item || []).find((f) => f.key === rest[1]);
    if (!sub) return null;
    if (sub.kind === "text" || sub.kind === "textarea") {
      return { section, container: items[index], key: sub.key, kind: sub.kind, max: sub.max_length || 200, desc: sub, list: desc };
    }
    if (sub.kind === "image") {
      return { section, container: items[index], key: sub.key, kind: "image", max: null, desc: sub, list: desc };
    }
    return null;
  }

  function clean(value, kind, max) {
    let text = String(value === null || value === undefined ? "" : value)
      .replace(/\u00a0/g, " ").replace(/\r\n?/g, "\n");
    if (kind !== "textarea") text = text.replace(/\s*\n\s*/g, " ");
    text = text.trim();
    return text.length > max ? text.slice(0, max) : text;
  }

  function getText(spec, types, path) {
    const target = resolve(spec, types, path);
    if (!target || !["text", "textarea", "label"].includes(target.kind)) return null;
    const value = target.container[target.key];
    return value === null || value === undefined ? "" : String(value);
  }

  /* Set a text value; true when the spec changed. */
  function setText(spec, types, path, value) {
    const target = resolve(spec, types, path);
    if (!target || !["text", "textarea", "label"].includes(target.kind)) return false;
    const next = clean(value, target.kind, target.max);
    if ((target.container[target.key] || "") === next) return false;
    target.container[target.key] = next;
    return true;
  }

  function getImage(spec, types, path) {
    const target = resolve(spec, types, path);
    if (!target || target.kind !== "image") return undefined;
    const value = target.container[target.key];
    return Number.isInteger(value) ? value : null;
  }

  function setImage(spec, types, path, assetId) {
    const target = resolve(spec, types, path);
    if (!target || target.kind !== "image") return false;
    if (assetId !== null && !(Number.isInteger(assetId) && assetId > 0)) return false;
    if (target.container[target.key] === assetId) return false;
    target.container[target.key] = assetId;
    return true;
  }

  function defaultValue(desc) {
    switch (desc.kind) {
      case "text": case "textarea": return "";
      case "bool": return desc.default === undefined ? true : Boolean(desc.default);
      case "select": case "icon": return desc.default === undefined ? (desc.options && desc.options[0] ? desc.options[0].key : "") : desc.default;
      case "image": return null;
      case "action": return { kind: "none", label: "", target: "" };
      case "list": return [];
      default: return null;
    }
  }

  /* Append an item to a list field ("gallery:images"); returns its index or -1. */
  function addItem(spec, types, path, values) {
    const target = resolve(spec, types, path);
    if (!target || target.kind !== "list") return -1;
    const desc = target.desc;
    const items = Array.isArray(target.container[target.key]) ? target.container[target.key] : [];
    if (items.length >= (desc.max_items || 0)) return -1;
    const item = Object.fromEntries((desc.item || []).map((sub) => [sub.key, defaultValue(sub)]));
    Object.entries(values || {}).forEach(([key, value]) => {
      if (Object.prototype.hasOwnProperty.call(item, key)) item[key] = value;
    });
    items.push(item);
    target.container[target.key] = items;
    return items.length - 1;
  }

  /* The first image sub-field of a list ("image" of gallery items), or null. */
  function listImageKey(spec, types, path) {
    const target = resolve(spec, types, path);
    if (!target || target.kind !== "list") return null;
    const sub = (target.desc.item || []).find((f) => f.kind === "image");
    return sub ? sub.key : null;
  }

  return { parse, resolve, getText, setText, getImage, setImage, addItem, listImageKey, defaultValue, clean };
});
