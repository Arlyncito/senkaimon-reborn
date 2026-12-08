import { $, $$, initDismissibleMessages, notify } from "../utils/dom";
import { confirmAction } from "../utils/confirm";
import { handleFocusTrap } from "../utils/dialog";
import { initNotificationTray } from "../utils/notifications";

function initAdminShell(): void {
  const menuToggle = $<HTMLButtonElement>("[data-admin-menu-toggle]");
  const sidebar = $("#admin-navigation");
  const backdrop = $<HTMLButtonElement>("[data-admin-menu-close]");
  const main = $(".admin-main");

  const setMenuOpen = (open: boolean) => {
    if (!sidebar || !menuToggle || !backdrop) return;
    sidebar.classList.toggle("is-open", open);
    document.body.classList.toggle("admin-menu-open", open);
    menuToggle.setAttribute("aria-expanded", String(open));
    backdrop.hidden = !open;
    if (main) {
      if (open) main.setAttribute("inert", "");
      else main.removeAttribute("inert");
    }
    if (open) {
      const firstLink = $<HTMLElement>("nav a", sidebar);
      window.setTimeout(() => firstLink?.focus(), 40);
    } else {
      menuToggle.focus();
    }
  };

  menuToggle?.addEventListener("click", () => {
    setMenuOpen(menuToggle.getAttribute("aria-expanded") !== "true");
  });
  backdrop?.addEventListener("click", () => setMenuOpen(false));

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && menuToggle?.getAttribute("aria-expanded") === "true") {
      event.preventDefault();
      setMenuOpen(false);
    }
  });

  sidebar?.addEventListener("keydown", (event) => {
    if (menuToggle?.getAttribute("aria-expanded") === "true") {
      handleFocusTrap(sidebar, event);
    }
  });

  sidebar?.querySelectorAll("nav a").forEach((link) => {
    link.addEventListener("click", () => {
      if (window.matchMedia("(max-width: 760px)").matches) setMenuOpen(false);
    });
  });

  window.matchMedia("(min-width: 761px)").addEventListener("change", (event) => {
    if (event.matches && menuToggle?.getAttribute("aria-expanded") === "true") {
      setMenuOpen(false);
    }
  });

  // Bulk product selection
  const selectAll = $<HTMLInputElement>("[data-select-all]");
  const productCheckboxes = $$<HTMLInputElement>("[data-product-select]");
  selectAll?.addEventListener("change", () => {
    productCheckboxes.forEach((checkbox) => {
      checkbox.checked = selectAll.checked;
    });
  });
  productCheckboxes.forEach((checkbox) => {
    checkbox.addEventListener("change", () => {
      if (!selectAll) return;
      selectAll.checked =
        productCheckboxes.length > 0 && productCheckboxes.every((item) => item.checked);
      selectAll.indeterminate =
        productCheckboxes.some((item) => item.checked) && !selectAll.checked;
    });
  });

  $("[data-bulk-action]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget as HTMLButtonElement;
    if (button.dataset.confirmed === "true") {
      delete button.dataset.confirmed;
      return;
    }
    const selected = productCheckboxes.filter((checkbox) => checkbox.checked).length;
    if (!selected) {
      event.preventDefault();
      notify("Selecciona al menos un producto.", "warning");
      return;
    }
    const action = $<HTMLSelectElement>(".bulk-product-form select[name='action']")?.value;
    if (!action) {
      event.preventDefault();
      notify("Elige la acción que quieres aplicar.", "warning");
      return;
    }
    if (action === "archive") {
      event.preventDefault();
      const confirmed = await confirmAction(`¿Archivar ${selected} producto(s) seleccionado(s)?`);
      if (confirmed) {
        button.dataset.confirmed = "true";
        button.click();
      }
    }
  });

  // Unified non-blocking confirmation dialog for destructive admin forms
  document.addEventListener("click", async (event) => {
    const trigger = (event.target as Element).closest<HTMLButtonElement>("[data-confirm]");
    if (!trigger) return;
    if (trigger.dataset.confirmed === "true") {
      delete trigger.dataset.confirmed;
      return;
    }
    event.preventDefault();
    const message = trigger.dataset.confirm || "¿Deseas continuar con esta acción?";
    const confirmed = await confirmAction(message);
    if (confirmed) {
      trigger.dataset.confirmed = "true";
      trigger.click();
    }
  });
}

initAdminShell();
initDismissibleMessages();
initNotificationTray();

// Dynamic formset rows (+ Agregar campo / + Agregar paquete) & options visibility
const syncFieldOptionsVisibility = (row: Element) => {
  const typeSelect = row.querySelector<HTMLSelectElement>('select[name$="-field_type"]');
  const optionsWrap = row.querySelector<HTMLElement>('[data-field-name="options"]');
  if (typeSelect && optionsWrap) {
    optionsWrap.hidden = typeSelect.value !== "choice";
  }
};

$$(".recharge-admin-row").forEach(syncFieldOptionsVisibility);

document.addEventListener("change", (event) => {
  const target = event.target as HTMLElement;
  if (target.matches('select[name$="-field_type"]')) {
    const row = target.closest(".recharge-admin-row");
    if (row) syncFieldOptionsVisibility(row);
  }
});

$$<HTMLButtonElement>("[data-add-formset-row]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const prefix = btn.dataset.addFormsetRow || "";
    const container = $(`#formset-rows-${prefix}`);
    const tpl = $<HTMLTemplateElement>(`#formset-empty-${prefix}`);
    const totalInput = $<HTMLInputElement>(`#id_${prefix}-TOTAL_FORMS`);
    if (!container || !tpl || !totalInput) return;
    const index = Number(totalInput.value || 0);
    const html = tpl.innerHTML.replaceAll("__prefix__", String(index));
    container.insertAdjacentHTML("beforeend", html);
    totalInput.value = String(index + 1);
    const addedRow = container.lastElementChild;
    if (addedRow) syncFieldOptionsVisibility(addedRow);
  });
});
