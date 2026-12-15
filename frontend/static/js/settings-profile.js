/* Settings → Profile (stage 11.3): the user's own data for the {{my_*}} template variables. */
(() => {
  "use strict";

  const PS = window.PS;
  const form = document.getElementById("cm-profile");
  if (!form) return;
  const FIELDS = ["name", "company", "position", "phone", "email", "website", "telegram", "signature"];

  async function load() {
    try {
      const profile = await PS.api("/api/comms/profile");
      FIELDS.forEach((name) => { form.elements[name].value = profile[name] || ""; });
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    const body = Object.fromEntries(FIELDS.map((name) => [name, form.elements[name].value.trim()]));
    button.disabled = true;
    try {
      const saved = await PS.api("/api/comms/profile", { method: "PUT", body: JSON.stringify(body) });
      FIELDS.forEach((name) => { form.elements[name].value = saved[name] || ""; });
      PS.toast("Профіль збережено", "success");
    } catch (error) {
      const detail = Array.isArray(error.details) && error.details[0];
      const field = detail && Array.isArray(detail.loc) ? detail.loc[detail.loc.length - 1] : null;
      if (field && form.elements[field]) form.elements[field].focus();
      PS.toast(detail && detail.msg ? String(detail.msg).replace(/^Value error, /, "") : error.message, "error");
    } finally {
      button.disabled = false;
    }
  });

  load();
})();
