/* Reusable geography picker: region > raion > hromada cascade + settlement search. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;

  const option = (value, label) => h("option", { value }, label);

  function describe(place) {
    return [place.category_label, place.raion_name, place.hromada_name, place.region_name]
      .filter(Boolean)
      .join(" · ");
  }

  function createGeoPicker(root, options = {}) {
    const find = (selector) => root.querySelector(selector);
    const els = {
      all: find("[data-pk-all]"),
      region: find("[data-pk-region]"),
      raion: find("[data-pk-raion]"),
      hromada: find("[data-pk-hromada]"),
      search: find("[data-pk-search]"),
      results: find("[data-pk-results]"),
      chips: find("[data-pk-chips]"),
      summary: find("[data-pk-summary]"),
    };
    const onChange = options.onChange || (() => {});
    const selected = new Map();
    let searchToken = 0;

    function fillSelect(select, placeholder, items) {
      select.replaceChildren(option("", placeholder));
      items.forEach((item) => select.append(option(String(item.id), item.name)));
      select.disabled = items.length === 0;
    }

    async function loadChildren(parentId, level) {
      const path = parentId
        ? `/api/geo/children?parent_id=${encodeURIComponent(parentId)}`
        : "/api/geo/children";
      const items = await PS.api(path);
      return items.filter((item) => item.level === level);
    }

    const scopeId = () => els.hromada.value || els.raion.value || els.region.value || "";

    function renderSummary() {
      if (els.all.checked) {
        els.summary.textContent = "Режим: уся Україна";
      } else if (selected.size === 0) {
        els.summary.textContent = "Нічого не вибрано";
      } else {
        els.summary.textContent = `Вибрано населених пунктів: ${selected.size}`;
      }
    }

    function markSelected() {
      els.results.querySelectorAll("[data-id]").forEach((button) => {
        button.classList.toggle("is-selected", selected.has(Number(button.dataset.id)));
      });
    }

    function renderChips() {
      const chips = [...selected.values()].map((place) =>
        h(
          "span",
          { class: "chip" },
          place.name,
          h(
            "button",
            {
              type: "button",
              class: "chip__x",
              "aria-label": `Прибрати ${place.name}`,
              onclick: () => toggle(place),
            },
            "×"
          )
        )
      );
      els.chips.replaceChildren(...chips);
      renderSummary();
    }

    function toggle(place) {
      if (selected.has(place.id)) {
        selected.delete(place.id);
      } else {
        selected.set(place.id, place);
      }
      renderChips();
      markSelected();
      onChange(getSelection());
    }

    function renderResults(data) {
      els.results.hidden = false;
      if (!data.items.length) {
        els.results.replaceChildren(
          h("li", { class: "picker__empty muted small" }, "Нічого не знайдено")
        );
        return;
      }
      const rows = data.items.map((place) =>
        h(
          "li",
          {},
          h(
            "button",
            {
              type: "button",
              class: "picker__item" + (selected.has(place.id) ? " is-selected" : ""),
              "data-id": place.id,
              onclick: () => toggle(place),
            },
            h("strong", {}, place.name),
            h("span", { class: "muted small" }, describe(place))
          )
        )
      );
      if (data.total > data.items.length) {
        rows.push(
          h(
            "li",
            { class: "picker__empty muted small" },
            `Показано ${data.items.length} з ${data.total}. Уточни запит.`
          )
        );
      }
      els.results.replaceChildren(...rows);
    }

    async function runSearch() {
      const text = els.search.value.trim();
      const scope = scopeId();
      if (els.all.checked || (text.length < 2 && !scope)) {
        els.results.hidden = true;
        els.results.replaceChildren();
        return;
      }
      const token = ++searchToken;
      const params = new URLSearchParams({ limit: "30" });
      if (text) params.set("q", text);
      if (scope) params.set("scope_id", scope);
      try {
        const data = await PS.api(`/api/geo/places?${params}`);
        if (token === searchToken) renderResults(data);
      } catch (error) {
        if (token === searchToken) PS.toast(error.message, "error");
      }
    }

    async function onRegionChange() {
      fillSelect(els.raion, "Усі райони", []);
      fillSelect(els.hromada, "Усі громади", []);
      if (els.region.value) {
        try {
          fillSelect(els.raion, "Усі райони", await loadChildren(els.region.value, 2));
        } catch (error) {
          PS.toast(error.message, "error");
        }
      }
      runSearch();
    }

    async function onRaionChange() {
      fillSelect(els.hromada, "Усі громади", []);
      if (els.raion.value) {
        try {
          fillSelect(els.hromada, "Усі громади", await loadChildren(els.raion.value, 3));
        } catch (error) {
          PS.toast(error.message, "error");
        }
      }
      runSearch();
    }

    function onAllChange() {
      const on = els.all.checked;
      if (on) {
        selected.clear();
        renderChips();
        onChange(getSelection());
      }
      els.region.disabled = on;
      els.search.disabled = on;
      els.raion.disabled = on || els.raion.options.length <= 1;
      els.hromada.disabled = on || els.hromada.options.length <= 1;
      renderSummary();
      runSearch();
    }

    async function loadRegions() {
      try {
        fillSelect(els.region, "Усі області", await loadChildren(null, 1));
      } catch (error) {
        PS.toast(error.message, "error");
      }
      fillSelect(els.raion, "Усі райони", []);
      fillSelect(els.hromada, "Усі громади", []);
    }

    function getSelection() {
      return {
        allUkraine: els.all.checked,
        places: [...selected.values()].map((place) => ({
          id: place.id,
          code: place.code,
          name: place.name,
        })),
      };
    }

    // Preset the chosen places (editing a saved campaign): [{id, name}, ...].
    function setPlaces(places) {
      selected.clear();
      (places || []).forEach((place) => selected.set(place.id, place));
      renderChips();
      markSelected();
      onChange(getSelection());
    }

    function clear() {
      selected.clear();
      els.search.value = "";
      els.results.hidden = true;
      renderChips();
      onChange(getSelection());
    }

    els.all.addEventListener("change", onAllChange);
    els.region.addEventListener("change", onRegionChange);
    els.raion.addEventListener("change", onRaionChange);
    els.hromada.addEventListener("change", runSearch);
    els.search.addEventListener("input", PS.debounce(runSearch, 250));

    loadRegions();
    renderSummary();

    return { getSelection, clear, setPlaces, reload: loadRegions };
  }

  window.PS.createGeoPicker = createGeoPicker;
})();

