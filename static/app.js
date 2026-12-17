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
  let visible = [];
  let active = -1;

  function setActive(index) {
    active = index;
    for (const choice of choices) choice.removeAttribute("data-active");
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
