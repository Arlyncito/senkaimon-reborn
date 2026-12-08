import { $, $$, initDismissibleMessages, notify } from "../utils/dom";
import { confirmAction, promptReasonAction, showAdminToast } from "../utils/confirm";
import { handleFocusTrap } from "../utils/dialog";
import { copyToClipboard } from "../utils/forms";
import { initNotificationTray } from "../utils/notifications";
import { initDashboardCharts } from "./charts";

function isTypingContext(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

function initAdminShortcuts(): void {
  const globalSearch = $<HTMLInputElement>("#admin-global-query");

  document.addEventListener("keydown", (event) => {
    const key = event.key.toLowerCase();

    // "/" outside text inputs OR Ctrl+K / Cmd+K -> focus global search
    if (
      ((event.ctrlKey || event.metaKey) && key === "k") ||
      (event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey && !isTypingContext(event.target))
    ) {
      if (!globalSearch) return;
      event.preventDefault();
      globalSearch.focus();
      globalSearch.select();
      return;
    }

    // Ctrl+S / Cmd+S -> save active admin editor/detail form
    if ((event.ctrlKey || event.metaKey) && key === "s") {
      const saveBtn = $<HTMLButtonElement>(
        'form.admin-form button[type="submit"], form[data-shortcut-save] button[type="submit"], .order-action-form button[type="submit"]',
      );
      if (!saveBtn) return;
      event.preventDefault();
      saveBtn.click();
    }
  });
}

function initSwalAdminToasts(): void {
  $$<HTMLElement>("[data-admin-swal-toast]").forEach((node) => {
    const text = $(".message-body", node)?.textContent?.trim() || "";
    if (!text) return;
    const rawLevel = node.dataset.toastLevel || "info";
    const icon =
      rawLevel === "error" || rawLevel === "warning" || rawLevel === "success" ? rawLevel : "info";
    showAdminToast(text, icon);
    node.classList.add("is-toast-promoted");
  });
}

function initAdminCopyButtons(): void {
  document.addEventListener("click", (event) => {
    const btn = (event.target as Element).closest<HTMLElement>("[data-copy-text]");
    if (!btn) return;
    const value = btn.dataset.copyText || "";
    const label = btn.dataset.copyLabel || "Dato";
    if (!value) return;
    void copyToClipboard(value, `${label} copiado al portapapeles.`, (msg) =>
      showAdminToast(msg, "success"),
    );
  });

  document.addEventListener("click", (event) => {
    const printBtn = (event.target as Element).closest<HTMLElement>("[data-print-receipt]");
    if (!printBtn) return;
    window.print();
  });
}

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
      const confirmed = await confirmAction(`¿Archivar ${selected} producto(s) seleccionado(s)?`, {
        danger: true,
      });
      if (confirmed) {
        button.dataset.confirmed = "true";
        button.click();
      }
    }
  });

  // Bulk orders selection
  const selectAllOrders = $<HTMLInputElement>("[data-select-all-orders]");
  const orderCheckboxes = $$<HTMLInputElement>("[data-order-select]");
  selectAllOrders?.addEventListener("change", () => {
    orderCheckboxes.forEach((cb) => {
      cb.checked = selectAllOrders.checked;
    });
  });
  orderCheckboxes.forEach((cb) => {
    cb.addEventListener("change", () => {
      if (!selectAllOrders) return;
      selectAllOrders.checked =
        orderCheckboxes.length > 0 && orderCheckboxes.every((item) => item.checked);
      selectAllOrders.indeterminate =
        orderCheckboxes.some((item) => item.checked) && !selectAllOrders.checked;
    });
  });

  $("[data-bulk-order-action]")?.addEventListener("click", async (event) => {
    const btn = event.currentTarget as HTMLButtonElement;
    if (btn.dataset.confirmed === "true") {
      delete btn.dataset.confirmed;
      return;
    }
    const selected = orderCheckboxes.filter((cb) => cb.checked).length;
    if (!selected) {
      event.preventDefault();
      showAdminToast("Selecciona al menos un pedido.", "warning");
      return;
    }
    const targetStatus = $<HTMLSelectElement>("#bulk-orders-form select[name='status']")?.value;
    if (!targetStatus) {
      event.preventDefault();
      showAdminToast("Selecciona un estado destino.", "warning");
      return;
    }
    event.preventDefault();
    const isCancel = targetStatus === "cancelled";
    const confirmed = await confirmAction(
      `¿Aplicar el cambio de estado a ${selected} pedido(s) seleccionado(s)?`,
      { danger: isCancel },
    );
    if (confirmed) {
      btn.dataset.confirmed = "true";
      btn.click();
    }
  });

  // SweetAlert2 confirmation dialogs
  document.addEventListener("click", async (event) => {
    const trigger = (event.target as Element).closest<HTMLButtonElement>("[data-confirm]");
    if (!trigger) return;
    if (trigger.dataset.confirmed === "true") {
      delete trigger.dataset.confirmed;
      return;
    }
    event.preventDefault();
    const message = trigger.dataset.confirm || "¿Deseas continuar con esta acción?";
    const isDanger = trigger.classList.contains("button-danger") || trigger.dataset.danger === "true";
    const confirmed = await confirmAction(message, { danger: isDanger });
    if (confirmed) {
      trigger.dataset.confirmed = "true";
      trigger.click();
    }
  });

  // SweetAlert2 reason prompt (reviews moderation / deletion)
  document.addEventListener("click", async (event) => {
    const trigger = (event.target as Element).closest<HTMLButtonElement>("[data-reason-prompt]");
    if (!trigger) return;
    if (trigger.dataset.confirmed === "true") {
      delete trigger.dataset.confirmed;
      return;
    }
    event.preventDefault();
    const form = trigger.closest("form");
    const noteInput = form?.querySelector<HTMLInputElement>('input[name="note"]');
    const reason = await promptReasonAction({
      title: trigger.dataset.reasonTitle || "Motivo de moderación",
      text: trigger.dataset.reasonText || "",
      placeholder: trigger.dataset.reasonPlaceholder || "Escribe una nota o motivo...",
      confirmText: trigger.dataset.reasonConfirm || "Confirmar",
      danger: trigger.classList.contains("button-danger"),
      required: trigger.dataset.reasonRequired === "true",
    });
    if (reason === null) return;
    if (noteInput) noteInput.value = reason;
    trigger.dataset.confirmed = "true";
    trigger.click();
  });
}

function initCascadeFilters(): void {
  const deptSelect = $<HTMLSelectElement>("[data-cascade-department]");
  const catSelect = $<HTMLSelectElement>("[data-cascade-category]");
  if (!deptSelect || !catSelect) return;

  const syncCategories = (): void => {
    const deptCode = deptSelect.value;
    let selectedStillVisible = false;
    Array.from(catSelect.options).forEach((option) => {
      if (!option.value) {
        option.hidden = false;
        return;
      }
      const optDept = option.dataset.department || "";
      const visible = !deptCode || optDept === deptCode;
      option.hidden = !visible;
      option.disabled = !visible;
      if (visible && option.selected) {
        selectedStillVisible = true;
      }
    });
    if (catSelect.value && !selectedStillVisible) {
      catSelect.value = "";
    }
  };

  deptSelect.addEventListener("change", syncCategories);
  syncCategories();
}

function initQuickModals(): void {
  // Quick edit product modal
  const productDialog = $<HTMLDialogElement>("#product-quick-edit-dialog");
  if (productDialog) {
    const form = $<HTMLFormElement>("#product-quick-edit-form", productDialog);
    const titleEl = $<HTMLElement>("[data-quick-product-name]", productDialog);
    const priceInput = $<HTMLInputElement>('input[name="price"]', productDialog);
    const saleInput = $<HTMLInputElement>('input[name="sale_price"]', productDialog);
    const availSelect = $<HTMLSelectElement>('select[name="availability_status"]', productDialog);
    const activeCb = $<HTMLInputElement>('input[name="active"]', productDialog);
    const featuredCb = $<HTMLInputElement>('input[name="featured"]', productDialog);

    $$<HTMLButtonElement>("[data-quick-edit-product]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!form) return;
        form.action = btn.dataset.quickEditUrl || "";
        if (titleEl) titleEl.textContent = btn.dataset.productName || "Producto";
        if (priceInput) priceInput.value = btn.dataset.productPrice || "";
        if (saleInput) saleInput.value = btn.dataset.productSalePrice || "";
        if (availSelect) availSelect.value = btn.dataset.productAvailability || "";
        if (activeCb) activeCb.checked = btn.dataset.productActive === "1";
        if (featuredCb) featuredCb.checked = btn.dataset.productFeatured === "1";
        productDialog.showModal();
      });
    });
  }

  // Quick inventory adjust modal
  const invDialog = $<HTMLDialogElement>("#inventory-quick-adjust-dialog");
  if (invDialog) {
    const productSelect = $<HTMLInputElement>('input[name="product"]', invDialog);
    const productLabel = $<HTMLElement>("[data-quick-inv-name]", invDialog);
    const currentStock = $<HTMLElement>("[data-quick-inv-current]", invDialog);

    $$<HTMLButtonElement>("[data-quick-inv-adjust]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (productSelect) productSelect.value = btn.dataset.productId || "";
        if (productLabel) productLabel.textContent = btn.dataset.productName || "Producto";
        if (currentStock) currentStock.textContent = btn.dataset.productStock || "0";
        invDialog.showModal();
      });
    });
  }

  $$<HTMLElement>("[data-close-dialog]").forEach((btn) => {
    btn.addEventListener("click", () => {
      btn.closest("dialog")?.close();
    });
  });
}

function initFormsets(): void {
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

  document.addEventListener("click", (event) => {
    const removeBtn = (event.target as Element).closest<HTMLButtonElement>("[data-remove-formset-row]");
    if (!removeBtn) return;
    const row = removeBtn.closest<HTMLElement>(".recharge-admin-row");
    if (!row) return;
    const deleteCheckbox = row.querySelector<HTMLInputElement>('input[type="checkbox"][name$="-DELETE"]');
    if (deleteCheckbox) {
      deleteCheckbox.checked = true;
    }
    row.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(
      "input, select, textarea",
    ).forEach((input) => {
      if (input.type !== "hidden" && input !== deleteCheckbox) {
        input.required = false;
      }
    });
    row.hidden = true;
    row.classList.add("is-removed-row");
  });
}

initAdminShell();
initAdminShortcuts();
initSwalAdminToasts();
initAdminCopyButtons();
initDismissibleMessages();
initNotificationTray();
initDashboardCharts();
initCascadeFilters();
initQuickModals();
initFormsets();
