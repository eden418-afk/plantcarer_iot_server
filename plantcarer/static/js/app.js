document.querySelectorAll("[data-auto-submit]").forEach((form) => {
  form.querySelectorAll("select,input[type='checkbox'],input[type='radio']").forEach((field) => {
    field.addEventListener("change", () => form.submit());
  });
});

document.querySelectorAll("input[data-range-output]").forEach((input) => {
  const output = document.getElementById(input.dataset.rangeOutput);
  const update = () => {
    if (output) {
      output.textContent = `${input.value}${input.dataset.suffix || ""}`;
    }
  };
  update();
  input.addEventListener("input", update);
});

document.querySelectorAll("[data-local-filter-input]").forEach((input) => {
  input.addEventListener("input", () => {
    const target = document.querySelector(input.dataset.localFilterInput);
    if (!target) {
      return;
    }
    const term = input.value.trim().toLowerCase();
    target.querySelectorAll("[data-device-card]").forEach((card) => {
      card.style.display = card.textContent.toLowerCase().includes(term) ? "" : "none";
    });
  });
});

document.querySelectorAll("[data-tab-scope]").forEach((scope) => {
  const buttons = Array.from(scope.querySelectorAll("[data-tab-target]"));
  const panels = Array.from(scope.querySelectorAll("[data-tab-panel]"));
  if (!buttons.length || !panels.length) {
    return;
  }

  const activate = (target) => {
    buttons.forEach((button) => {
      const isActive = button.dataset.tabTarget === target;
      button.classList.toggle("active", isActive);
      button.setAttribute("aria-selected", isActive ? "true" : "false");
    });
    panels.forEach((panel) => {
      panel.classList.toggle("is-active", panel.dataset.tabPanel === target);
    });
  };

  buttons.forEach((button) => {
    button.addEventListener("click", () => activate(button.dataset.tabTarget));
  });

  activate(buttons.find((button) => button.classList.contains("active"))?.dataset.tabTarget || buttons[0].dataset.tabTarget);
});

const refreshSeconds = Number(document.body.dataset.refreshSeconds || "");
if (refreshSeconds > 0) {
  window.setTimeout(() => window.location.reload(), refreshSeconds * 1000);
}
