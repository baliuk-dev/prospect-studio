/* Settings: save the animations toggle to /api/settings/ui. */
(() => {
  "use strict";

  const PS = window.PS;
  const checkbox = document.getElementById("ui-animations");
  if (!checkbox) return;

  checkbox.addEventListener("change", async () => {
    const desired = checkbox.checked;
    checkbox.disabled = true;
    try {
      const saved = await PS.api("/api/settings/ui", {
        method: "PUT",
        body: JSON.stringify({ animations: desired }),
      });
      document.body.dataset.animations = saved.animations ? "on" : "off";
      PS.toast(saved.animations ? "Анімації увімкнено" : "Анімації вимкнено", "success");
    } catch (error) {
      checkbox.checked = !desired;
      PS.toast(error.message, "error");
    } finally {
      checkbox.disabled = false;
    }
  });
})();

