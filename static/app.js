document.querySelectorAll("form[data-busy]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    const button = event.submitter;
    if (form.dataset.submitting) {
      event.preventDefault();
      return;
    }
    if (button?.dataset.progress) {
      form.dataset.submitting = "true";
      form.setAttribute("aria-busy", "true");
      const original = button.textContent;
      button.textContent = button.dataset.progress;
      window.addEventListener("pageshow", () => {
        delete form.dataset.submitting;
        form.removeAttribute("aria-busy");
        button.textContent = original;
      }, { once: true });
    }
  });
});

const foldChoice = (value) => value.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

document.querySelectorAll("[data-picker]").forEach((picker) => {
  const input = picker.querySelector("input[type=search]");
  const list = picker.querySelector("[role=listbox]");
  const choices = Array.from(list.querySelectorAll("[data-choice]"));
  const selected = picker.querySelector(".picker-selected");
  const empty = list.querySelector(".picker-empty");
  const custom = list.querySelector("[data-picker-custom]");
  let visible = [];
  let active = -1;

  function setActive(index) {
    active = index;
    for (const choice of [...choices, ...(custom ? [custom] : [])]) choice.removeAttribute("data-active");
    if (active < 0) {
      input.removeAttribute("aria-activedescendant");
      return;
    }
    visible[active].setAttribute("data-active", "");
    input.setAttribute("aria-activedescendant", visible[active].id);
    visible[active].scrollIntoView({ block: "nearest" });
  }

  function filter() {
    const terms = foldChoice(input.value.trim()).split(/\s+/);
    const picked = new Set(Array.from(selected.querySelectorAll("input"), (field) => field.value));
    visible = choices.filter((choice) => {
      const matchable = foldChoice(choice.dataset.choice + " " + choice.dataset.alias);
      const match = terms.every((term) => matchable.includes(term)) && !picked.has(choice.dataset.choice);
      choice.hidden = !match;
      return match;
    });
    if (custom) {
      const value = input.value.trim();
      const valid = value.length > 0 && value.length <= 80 && !/[,\r\n]/.test(value)
        && ![...choices.map(choice => choice.dataset.choice), ...picked].some(choice => foldChoice(choice) === foldChoice(value));
      custom.hidden = !valid;
      if (valid) {
        custom.dataset.choice = value;
        custom.textContent = 'Agregar "' + value + '"';
        visible.push(custom);
      } else delete custom.dataset.choice;
    }
    empty.hidden = Boolean(visible.length);
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    setActive(-1);
  }

  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    setActive(-1);
  }

  function add(choice) {
    if (picker.dataset.multiple !== "true") selected.replaceChildren();
    const value = choice.dataset.choice;
    const chip = document.createElement("span");
    chip.className = "picker-chip";
    const hidden = document.createElement("input");
    hidden.type = "hidden";
    hidden.name = picker.dataset.field;
    hidden.value = value;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.setAttribute("aria-label", "Quitar " + value);
    remove.textContent = value + " ×";
    chip.append(hidden);
    if (picker.hasAttribute("data-ranked")) {
      for (const [step, label, arrow] of [[-1, "Subir", "↑"], [1, "Bajar", "↓"]]) {
        const move = document.createElement("button");
        move.type = "button";
        move.dataset.move = step;
        move.setAttribute("aria-label", label + " prioridad de " + value);
        move.textContent = arrow;
        chip.append(move);
      }
    }
    chip.append(remove);
    selected.append(chip);
    input.value = "";
    input.focus();
    close();
  }

  input.addEventListener("focus", filter);
  input.addEventListener("click", () => { if (list.hidden) filter(); });
  input.addEventListener("input", filter);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      close();
    } else if (["ArrowDown", "ArrowUp"].includes(event.key)) {
      event.preventDefault();
      if (list.hidden) filter();
      if (visible.length) {
        const index = active + (event.key === "ArrowDown" ? 1 : -1);
        setActive(Math.max(0, Math.min(visible.length - 1, index)));
      }
    } else if (event.key === "Enter" && !list.hidden) {
      event.preventDefault();
      if (visible[active]) add(visible[active]);
      else if (visible.length === 1) add(visible[0]);
    }
  });
  list.addEventListener("mousedown", (event) => event.preventDefault());
  list.addEventListener("click", (event) => {
    const choice = event.target.closest("[data-choice]");
    if (choice) add(choice);
  });
  selected.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    const chip = button?.closest(".picker-chip");
    if (!chip) return;
    const step = Number(button.dataset.move || 0);
    if (step) {
      const neighbour = step < 0 ? chip.previousElementSibling : chip.nextElementSibling;
      if (neighbour) {
        if (step < 0) neighbour.before(chip);
        else neighbour.after(chip);
        chip.querySelector(`button[data-move="${step}"]`).focus();
      }
      return;
    }
    chip.remove();
    input.focus();
  });
  picker.addEventListener("focusout", (event) => {
    if (!picker.contains(event.relatedTarget)) close();
  });
});


// Searchable multi-select menus used by the results filters. Menus are absolute
// overlays: opening or narrowing options does not reflow the filter grid.
document.querySelectorAll("[data-filter-picker]").forEach((picker) => {
  const trigger = picker.querySelector(".filter-trigger");
  const menu = picker.querySelector(".filter-menu");
  const search = picker.querySelector("[data-filter-search]");
  const options = picker.querySelector("[data-filter-options]");
  const value = picker.querySelector("[data-filter-value]");
  const empty = picker.querySelector("[data-filter-empty]");
  const add = picker.querySelector("[data-filter-add]");
  const items = () => Array.from(options.querySelectorAll("[data-filter-option]"));
  const checked = () => items().filter(item => item.querySelector("input").checked);
  const refresh = () => {
    const names = checked().map(item => item.dataset.filterOption);
    value.textContent = !names.length ? "Todos" : names.length === 1 ? names[0] : names.length + " seleccionados";
    value.title = names.join(", ");
  };
  const filter = () => {
    const term = foldChoice(search.value.trim());
    let matches = 0;
    for (const item of items()) {
      item.hidden = !foldChoice(item.dataset.filterOption).includes(term);
      if (!item.hidden) matches++;
    }
    const custom = search.value.trim();
    if (add) {
      add.hidden = !custom || custom.length > 80 || items().some(item => foldChoice(item.dataset.filterOption) === term);
      add.textContent = 'Usar "' + custom + '"';
    }
    empty.hidden = matches > 0 || (!!add && !add.hidden);
  };
  const close = (focus = false) => {
    menu.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    picker.classList.remove("menu-up", "menu-right");
    if (focus) trigger.focus();
  };
  const open = () => {
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    search.value = "";
    filter();
    const rect = menu.getBoundingClientRect();
    const t = trigger.getBoundingClientRect();
    picker.classList.toggle("menu-up", rect.bottom > innerHeight && t.top > innerHeight - t.bottom && t.top > 230);
    picker.classList.toggle("menu-right", rect.right > innerWidth - 8);
    search.focus({ preventScroll: true });
  };
  trigger.addEventListener("click", () => menu.hidden ? open() : close());
  search.addEventListener("input", filter);
  function acceptCustom() {
    if (!add || add.hidden) return;
    const custom = search.value.trim();
    const label = document.createElement("label");
    label.className = "check";
    label.dataset.filterOption = custom;
    const field = document.createElement("input");
    field.type = "checkbox";
    field.name = "location";
    field.value = custom;
    field.checked = true;
    const caption = document.createElement("span");
    caption.textContent = custom;
    label.append(field, caption);
    options.prepend(label);
    search.value = "";
    filter();
    refresh();
    search.focus();
  }
  add?.addEventListener("click", acceptCustom);
  options.addEventListener("change", refresh);
  picker.querySelector("[data-filter-clear]").addEventListener("click", () => {
    for (const item of checked()) item.querySelector("input").checked = false;
    refresh();
  });
  picker.querySelector("[data-filter-done]").addEventListener("click", () => close(true));
  picker.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !menu.hidden) {
      event.preventDefault();
      close(true);
    } else if (event.key === "Enter" && event.target === search) {
      event.preventDefault();
      const matches = items().filter(item => !item.hidden);
      if (add && !add.hidden && !matches.length) acceptCustom();
      else if (matches.length === 1) {
        const field = matches[0].querySelector("input");
        field.checked = !field.checked;
        refresh();
      }
    }
  });
  document.addEventListener("pointerdown", (event) => {
    if (!picker.contains(event.target)) close();
  });
  picker.addEventListener("focusout", (event) => {
    if (event.relatedTarget && !picker.contains(event.relatedTarget)) close();
  });
  picker.addEventListener("refresh-filter", refresh);
  refresh();
});
