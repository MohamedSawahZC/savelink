const CHECK = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 10.5 3.2 3L15 6.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const CHEVRON = '<svg class="chev" viewBox="0 0 20 20" aria-hidden="true"><path d="m6 8 4 4 4-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

let uid = 0;

export function createDropdown(root, { label, icon = "", onChange }) {
  // 1) Build the trigger button and the option list
  const id = `dd-${++uid}`;
  root.classList.add("dd");
  root.innerHTML = `
    <span class="sr-only" id="${id}-label"></span>
    <button type="button" class="dd-trigger" aria-haspopup="listbox" aria-expanded="false" aria-controls="${id}"
            aria-labelledby="${id}-label ${id}-value">
      ${icon}<span class="dd-value" id="${id}-value"></span>${CHEVRON}
    </button>
    <ul class="dd-list" id="${id}" role="listbox" tabindex="-1" aria-labelledby="${id}-label" hidden></ul>`;
  const trigger = root.querySelector(".dd-trigger");
  const list = root.querySelector(".dd-list");
  const state = { options: [], value: null, active: 0 };

  function setLabel(text) {
    root.querySelector(`#${id}-label`).textContent = text;
  }

  function render() {
    // 1) Show the chosen option on the trigger
    const chosen = state.options.find((o) => o.value === state.value) ?? state.options[0];
    root.querySelector(".dd-value").textContent = chosen?.label ?? "";

    // 2) Draw each option with its hint and checkmark
    list.replaceChildren(
      ...state.options.map((option, index) => {
        const item = document.createElement("li");
        item.id = `${id}-${index}`;
        item.setAttribute("role", "option");
        item.dataset.index = index;
        item.setAttribute("aria-selected", String(option.value === state.value));
        item.classList.toggle("active", index === state.active);
        item.innerHTML = `<span class="dd-label"></span><span class="dd-hint"></span>${CHECK}`;
        item.querySelector(".dd-label").textContent = option.label;
        item.querySelector(".dd-hint").textContent = option.hint ?? "";
        if (option.lang) item.lang = option.lang;
        return item;
      }),
    );
    list.setAttribute("aria-activedescendant", `${id}-${state.active}`);
  }

  function isOpen() {
    return !list.hidden;
  }

  function open() {
    // 1) Start on the chosen option
    state.active = Math.max(0, state.options.findIndex((o) => o.value === state.value));
    render();

    // 2) Show the list and move focus into it
    list.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    list.focus();
    list.children[state.active]?.scrollIntoView({ block: "nearest" });
  }

  function close(refocus = true) {
    list.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    if (refocus) trigger.focus();
  }

  function choose(index) {
    const option = state.options[index];
    close();
    if (!option || option.value === state.value) return;
    state.value = option.value;
    render();
    onChange?.(option.value);
  }

  function moveTo(index) {
    state.active = (index + state.options.length) % state.options.length;
    render();
    list.children[state.active]?.scrollIntoView({ block: "nearest" });
  }

  function onKey(event) {
    // 1) Handle navigation and selection keys
    const keys = {
      ArrowDown: () => moveTo(state.active + 1),
      ArrowUp: () => moveTo(state.active - 1),
      Home: () => moveTo(0),
      End: () => moveTo(state.options.length - 1),
      Enter: () => choose(state.active),
      " ": () => choose(state.active),
      Escape: () => close(),
      Tab: () => close(false),
    };
    if (keys[event.key]) {
      if (event.key !== "Tab") event.preventDefault();
      return keys[event.key]();
    }

    // 2) Jump to the next option starting with the typed letter
    if (event.key.length === 1) {
      const letter = event.key.toLowerCase();
      const order = state.options.map((_, i) => (state.active + 1 + i) % state.options.length);
      const hit = order.find((i) => state.options[i].label.toLowerCase().startsWith(letter));
      if (hit !== undefined) moveTo(hit);
    }
  }

  trigger.addEventListener("click", () => (isOpen() ? close() : open()));
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      open();
    }
  });
  list.addEventListener("keydown", onKey);
  list.addEventListener("focusout", (event) => {
    if (isOpen() && !root.contains(event.relatedTarget)) close(false);
  });
  list.addEventListener("click", (event) => {
    const item = event.target.closest("[role=option]");
    if (item) choose(Number(item.dataset.index));
  });
  list.addEventListener("pointermove", (event) => {
    const item = event.target.closest("[role=option]");
    if (item && Number(item.dataset.index) !== state.active) moveTo(Number(item.dataset.index));
  });
  document.addEventListener("pointerdown", (event) => {
    if (isOpen() && !root.contains(event.target)) close(false);
  });

  setLabel(label);
  return {
    setOptions(options, value = options[0]?.value) {
      state.options = options;
      state.value = value;
      render();
    },
    setValue(value) {
      state.value = value;
      render();
    },
    setLabel,
    get value() {
      return state.value;
    },
  };
}
