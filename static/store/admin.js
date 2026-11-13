(() => {
  "use strict";

  const menuToggle = document.querySelector("[data-admin-menu-toggle]");
  const sidebar = document.querySelector("#admin-navigation");
  const backdrop = document.querySelector("[data-admin-menu-close]");

  function setMenuOpen(open) {
    if (!sidebar || !menuToggle || !backdrop) return;
    sidebar.classList.toggle("is-open", open);
    document.body.classList.toggle("admin-menu-open", open);
    menuToggle.setAttribute("aria-expanded", String(open));
    backdrop.hidden = !open;
    if (!open) menuToggle.focus();
  }

  menuToggle?.addEventListener("click", () => {
    setMenuOpen(menuToggle.getAttribute("aria-expanded") !== "true");
  });
  backdrop?.addEventListener("click", () => setMenuOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && menuToggle?.getAttribute("aria-expanded") === "true") {
      setMenuOpen(false);
    }
  });
  sidebar?.querySelectorAll("nav a").forEach((link) => {
    link.addEventListener("click", () => {
      if (window.matchMedia("(max-width: 760px)").matches) setMenuOpen(false);
    });
  });

  const selectAll = document.querySelector("[data-select-all]");
  const productCheckboxes = [...document.querySelectorAll("[data-product-select]")];
  selectAll?.addEventListener("change", () => {
    productCheckboxes.forEach((checkbox) => {
      checkbox.checked = selectAll.checked;
    });
  });
  productCheckboxes.forEach((checkbox) => {
    checkbox.addEventListener("change", () => {
      if (selectAll) {
        selectAll.checked = productCheckboxes.length > 0
          && productCheckboxes.every((item) => item.checked);
        selectAll.indeterminate = productCheckboxes.some((item) => item.checked)
          && !selectAll.checked;
      }
    });
  });

  document.querySelector("[data-bulk-action]")?.addEventListener("click", (event) => {
    const selected = productCheckboxes.filter((checkbox) => checkbox.checked).length;
    if (!selected) {
      event.preventDefault();
      window.alert("Selecciona al menos un producto.");
      return;
    }
    const action = document.querySelector(".bulk-product-form select[name='action']")?.value;
    if (!action) {
      event.preventDefault();
      window.alert("Elige la acción que quieres aplicar.");
      return;
    }
    if (action === "archive" && !window.confirm(`¿Archivar ${selected} producto(s)?`)) {
      event.preventDefault();
    }
  });
})();
