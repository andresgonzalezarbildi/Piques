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
        && (!locations.length || locations.some((place) => fold(job.location).includes(place)))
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
    for (const control of form.elements) {
      if (control.name) {
        if (control.type === "checkbox") control.checked = filters.getAll(control.name).includes(control.value);
        else control.value = filters.get(control.name) || control.dataset.default || (control.name === "sort" ? "encaje" : "");
      }
    }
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
