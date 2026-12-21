const form = document.querySelector("[data-preview-filters]");
if (form) {
  const grid = document.querySelector(".offer-grid");
  const tabs = Array.from(document.querySelectorAll("[data-rubro]"));
  const cards = Array.from(grid.querySelectorAll("[data-offer]"), (element) => ({
    element,
    job: JSON.parse(element.dataset.offer),
  }));
  const fold = (value) => value.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

  function show(filters) {
    const rubro = filters.get("rubro") || "";
    const query = fold(filters.get("q") || "");
    const locations = filters.getAll("location").map(fold);
    const since = filters.get("since") || "";
    const until = filters.get("until") || "";
    const tags = filters.getAll("tag");
    const minimum = filters.get("salary");
    const singleCurrency = filters.getAll("currency").length === 1;
    const sort = filters.get("sort");
    const list = filters.get("view") === "lista";
    grid.classList.toggle("list-view", list);
    for (const link of document.querySelectorAll("[data-results-view]")) {
      const active = (link.dataset.resultsView === "lista") === list;
      link.classList.toggle("active", active);
      if (active) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
      const destination = new URLSearchParams(filters);
      destination.set("view", link.dataset.resultsView);
      link.href = "?" + destination.toString() + "#results-title";
    }
    let visible = 0;
    let ordered = cards;
    if (sort === "fecha") {
      ordered = [...cards].sort((a, b) => b.job.date.localeCompare(a.job.date));
    } else if (sort === "sueldo" && singleCurrency) {
      ordered = [...cards].sort((a, b) => (b.job.salary_value ?? -1) - (a.job.salary_value ?? -1));
    }
    for (const { element, job } of ordered) {
      const values = { mode: job.mode, level: job.level, interest: job.interest,
        eligibility: job.eligibility, currency: job.salary_value === null ? "" : job.currency };
      const exact = Object.entries(values).every(([key, value]) => !filters.has(key) || filters.getAll(key).includes(value));
      const matches = exact && (!rubro || job.rubros.includes(rubro))
        && (!tags.length || tags.some((tag) => job.tags.includes(tag)))
        && fold(job.title + " " + job.company).includes(query)
        && (!locations.length || locations.some((place) => {
          const loc = fold(job.location);
          if (place === "uruguay") return /uruguay|montevideo|maldonado|punta del este/.test(loc);
          if (place === "maldonado") return /maldonado|punta del este|san carlos|piriapolis|punta ballena|pan de azucar/.test(loc);
          if (place === "latinoamerica") return /latinoamerica|latam|latin america|uruguay/.test(loc);
          if (place === "remoto desde uruguay") return job.mode === "Remoto" && /uruguay|latinoamerica|latam|latin america|worldwide/.test(loc);
          return loc.includes(place);
        }))
        && (!since || (job.date && job.date >= since)) && (!until || (job.date && job.date <= until))
        && (!minimum || !singleCurrency || (job.salary_value !== null && job.salary_value >= Number(minimum)));
      element.hidden = !matches;
      grid.append(element);
      if (matches) visible += 1;
    }
    document.querySelector("#result-count").textContent = visible === 1 ? "1 oferta de ejemplo" : `${visible} ofertas de ejemplo`;
    document.querySelector("#no-results").hidden = visible !== 0;
    for (const tab of tabs) tab.classList.toggle("selected", tab.dataset.rubro === rubro);
  }

  function restore() {
    const filters = new URLSearchParams(location.search);
    const locationOptions = form.querySelector("#menu-location [data-filter-options]");
    for (const place of filters.getAll("location")) {
      if (!locationOptions || Array.from(locationOptions.querySelectorAll("input")).some(input => input.value === place)) continue;
      const label = document.createElement("label");
      label.className = "check";
      label.dataset.filterOption = place;
      const field = document.createElement("input");
      field.type = "checkbox";
      field.name = "location";
      field.value = place;
      const caption = document.createElement("span");
      caption.textContent = place;
      label.append(field, caption);
      locationOptions.prepend(label);
    }
    for (const control of form.elements) {
      if (control.name) {
        if (control.type === "checkbox") control.checked = filters.getAll(control.name).includes(control.value);
        else control.value = filters.get(control.name) || control.dataset.default || (control.name === "sort" ? "encaje" : control.name === "view" ? "tarjetas" : "");
      }
    }
    form.querySelectorAll("[data-filter-picker]").forEach(picker => picker.dispatchEvent(new Event("refresh-filter")));
    show(filters);
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const filters = new URLSearchParams(location.search);
    for (const control of form.elements) if (control.name) filters.delete(control.name);
    for (const [name, value] of new FormData(form)) if (value) filters.append(name, value);
    history.pushState(null, "", filters.size ? `?${filters}` : location.pathname);
    show(filters);
  });
  window.addEventListener("popstate", restore);
  restore();
}
