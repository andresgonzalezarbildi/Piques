document.querySelectorAll("form[data-busy]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    const button = event.submitter;
    if (button?.dataset.progress) {
      button.textContent = button.dataset.progress;
      button.disabled = true;
    }
  });
});

const searchForm = document.querySelector("[data-search]");
if (searchForm) {
  const select = searchForm.elements.rubro;
  const terms = searchForm.elements.terms;
  const initialCountry = searchForm.elements.country.value;
  select.addEventListener("change", () => {
    const option = select.selectedOptions[0];
    const preferences = JSON.parse(option.dataset.preferences || "{}");
    terms.value = preferences.terms ?? option.dataset.terms ?? "";
    const defaults = {strategy: "directa", days: "14", country: initialCountry};
    for (const name of ["strategy", "mode", "location", "country", "max_days", "days", "instructions", "skills"]) {
      searchForm.elements[name].value = preferences[name] ?? defaults[name] ?? "";
    }
  });
  const external = document.querySelector("[data-linkedin]");
  external.addEventListener("click", () => {
    const params = new URLSearchParams({ keywords: terms.value, location: searchForm.elements.location.value || searchForm.elements.country.value });
    const mode = {"Presencial": "1", "Remoto": "2", "Híbrido": "3"}[searchForm.elements.mode.value];
    if (mode) params.set("f_WT", mode);
    external.href = "https://www.linkedin.com/jobs/search/?" + params;
  });
}
