/* Categories page: list, create, edit, enable/disable, delete. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;

  const TAG_KEY = /^[a-z][a-z0-9_:\-]{0,63}$/;
  const TAG_VALUE = /^(\*|[A-Za-z0-9_:;.\-]{1,100})$/;

  const list = document.getElementById("cat-list");
  const dialog = document.getElementById("cat-dialog");
  const form = document.getElementById("cat-form");
  const title = document.getElementById("cat-dialog-title");
  const nameInput = document.getElementById("cat-name");
  const tagsInput = document.getElementById("cat-tags");
  const phrasesInput = document.getElementById("cat-phrases");
  const errorBox = document.getElementById("cat-error");
  const saveButton = document.getElementById("cat-save");

  let editingId = null;

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  function parseTags(text) {
    const tags = [];
    const lines = text.split("\n");
    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index].trim();
      if (!line) continue;
      const separator = line.indexOf("=");
      const key = (separator === -1 ? line : line.slice(0, separator)).trim();
      const value = separator === -1 ? "*" : line.slice(separator + 1).trim() || "*";
      if (!TAG_KEY.test(key)) {
        throw new Error(`Тег у рядку ${index + 1}: некоректний ключ «${key}»`);
      }
      if (!TAG_VALUE.test(value)) {
        throw new Error(`Тег у рядку ${index + 1}: некоректне значення «${value}»`);
      }
      tags.push({ source: "osm", key, value });
    }
    return tags;
  }

  const parsePhrases = (text) =>
    text.split("\n").map((line) => line.trim()).filter(Boolean);

  function openDialog(category) {
    editingId = category ? category.id : null;
    title.textContent = category ? "Редагування категорії" : "Нова категорія";
    nameInput.value = category ? category.name_uk : "";
    tagsInput.value = category ? category.tags.map((t) => `${t.key}=${t.value}`).join("\n") : "";
    phrasesInput.value = category ? category.phrases.join("\n") : "";
    showError("");
    dialog.showModal();
    nameInput.focus();
  }

  function card(category) {
    const badges = [h("span", { class: "badge" }, category.is_custom ? "Власна" : "Стандартна")];
    if (!category.is_active) {
      badges.push(h("span", { class: "badge badge--warning" }, "Вимкнена"));
    }

    const tags = category.tags.length
      ? category.tags.map((t) => h("code", { class: "tag" }, `${t.key}=${t.value}`))
      : [h("span", { class: "muted small" }, "Тегів немає: для пошуку знадобляться власні теги.")];

    const phrases = category.phrases.length
      ? category.phrases.map((p) => h("span", { class: "chip" }, p))
      : [h("span", { class: "muted small" }, "Фраз немає.")];

    const actions = [
      h("button", { type: "button", class: "btn btn--sm btn--text", onclick: () => openDialog(category) },
        h("span", {}, "Редагувати")),
      h("button", { type: "button", class: "btn btn--sm btn--text", onclick: () => toggleActive(category) },
        h("span", {}, category.is_active ? "Вимкнути" : "Увімкнути")),
    ];
    if (category.is_custom) {
      actions.push(
        h("button", { type: "button", class: "btn btn--sm btn--text btn--danger", onclick: () => remove(category) },
          h("span", {}, "Видалити"))
      );
    }

    return h(
      "article",
      { class: "card cat" + (category.is_active ? "" : " is-off") },
      h("div", { class: "cat__head" }, h("h2", { class: "cat__title" }, category.name_uk), ...badges),
      h("div", { class: "cat__row" }, tags),
      h("div", { class: "cat__row" }, phrases),
      h("div", { class: "cat__actions" }, actions)
    );
  }

  function render(categories) {
    if (!categories.length) {
      list.replaceChildren(h("p", { class: "muted" }, "Категорій немає. Додай першу кнопкою вгорі."));
      return;
    }
    list.replaceChildren(...categories.map(card));
  }

  async function load() {
    try {
      render(await PS.api("/api/categories?include_inactive=true"));
    } catch (error) {
      list.replaceChildren(h("p", { class: "note note--warning" }, error.message));
    }
  }

  async function toggleActive(category) {
    try {
      await PS.api(`/api/categories/${category.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !category.is_active }),
      });
      PS.toast(category.is_active ? "Категорію вимкнено" : "Категорію увімкнено", "success");
      await load();
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  async function remove(category) {
    if (!window.confirm(`Видалити категорію «${category.name_uk}»?`)) return;
    try {
      await PS.api(`/api/categories/${category.id}`, { method: "DELETE" });
      PS.toast("Категорію видалено", "success");
      await load();
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    showError("");

    const name = nameInput.value.trim();
    if (name.length < 2) {
      showError("Назва має містити щонайменше 2 символи");
      return;
    }

    let tags;
    try {
      tags = parseTags(tagsInput.value);
    } catch (error) {
      showError(error.message);
      return;
    }

    const payload = { name_uk: name, tags, phrases: parsePhrases(phrasesInput.value) };
    saveButton.disabled = true;
    try {
      if (editingId === null) {
        await PS.api("/api/categories", { method: "POST", body: JSON.stringify(payload) });
      } else {
        await PS.api(`/api/categories/${editingId}`, { method: "PATCH", body: JSON.stringify(payload) });
      }
      dialog.close();
      PS.toast("Категорію збережено", "success");
      await load();
    } catch (error) {
      showError(error.message);
    } finally {
      saveButton.disabled = false;
    }
  });

  document.querySelector("[data-add]").addEventListener("click", () => openDialog(null));
  document.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());

  load();
})();

