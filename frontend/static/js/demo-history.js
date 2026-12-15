/* Demo Studio editor (stage 10): undo / redo history of the working site_spec.

   States are JSON strings (an immutable snapshot each). record(state, key) adds a step;
   steps with the same key inside `windowMs` of each other are one step (typing in one
   field, dragging a colour slider), and a group that ends where it started disappears.
   undo() / redo() return the state to apply (or null). At most `limit` steps are kept.
   No DOM, no network: the same file runs in the browser (window.PSHistory) and in Node
   (tests/js). */
(function (root, factory) {
  "use strict";
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.PSHistory = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  function History(options) {
    const opts = options || {};
    this.limit = Math.max(1, Number(opts.limit) || 50);
    this.windowMs = Math.max(0, Number(opts.windowMs === undefined ? 1200 : opts.windowMs));
    this.now = typeof opts.now === "function" ? opts.now : () => Date.now();
    this.reset(opts.initial === undefined ? null : opts.initial);
  }

  History.prototype.reset = function reset(state) {
    this.past = [];
    this.future = [];
    this.present = state === undefined ? null : state;
    this.group = null;
  };

  /* A new state after a change. Returns true when the history changed. */
  History.prototype.record = function record(state, key) {
    if (typeof state !== "string" || state === this.present) {
      if (this.group && key && this.group.key === key) this.group.at = this.now();
      return false;
    }
    const at = this.now();
    const grouped = Boolean(key) && this.group !== null && this.group.key === key
      && at - this.group.at <= this.windowMs && this.past.length > 0;
    this.future = [];
    if (grouped) {
      this.present = state;
      this.group.at = at;
      // Typed and erased again: the group changed nothing, drop the step.
      if (this.past[this.past.length - 1] === state) {
        this.past.pop();
        this.group = null;
      }
      return true;
    }
    if (this.present !== null) this.past.push(this.present);
    if (this.past.length > this.limit) this.past.splice(0, this.past.length - this.limit);
    this.present = state;
    this.group = key ? { key, at } : null;
    return true;
  };

  /* The next change starts a new step even with the same key (focus left the field). */
  History.prototype.breakGroup = function breakGroup() { this.group = null; };

  /* The present state normalized by the server (same content): no new step. */
  History.prototype.replacePresent = function replacePresent(state) {
    if (typeof state === "string") this.present = state;
  };

  History.prototype.canUndo = function canUndo() { return this.past.length > 0; };
  History.prototype.canRedo = function canRedo() { return this.future.length > 0; };

  History.prototype.undo = function undo() {
    if (!this.past.length) return null;
    this.future.push(this.present);
    this.present = this.past.pop();
    this.group = null;
    return this.present;
  };

  History.prototype.redo = function redo() {
    if (!this.future.length) return null;
    this.past.push(this.present);
    this.present = this.future.pop();
    this.group = null;
    return this.present;
  };

  return { History };
});
