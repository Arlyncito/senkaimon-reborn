import { $, $$, csrfToken, escapeHtml, getStore, money, notify, prefersReducedMotion, saveStore } from "../utils/dom";
import { attachDialogBackdropClose } from "../utils/dialog";
import { clearFormErrors, setButtonLoading, setFieldError } from "../utils/forms";

export function initCatalogAndProduct(options: {
  registerProducts: (products: Array<Record<string, unknown>>) => void;
  syncFavoriteButtons: () => void;
  syncCompareButtons: () => void;
  applyFavoriteFilter: () => void;
}): void {
  const filterDialog = $<HTMLDialogElement>("#catalog-filter-dialog");
  const openFilterButton = $<HTMLButtonElement>("[data-open-filters]");
  attachDialogBackdropClose(filterDialog);

  openFilterButton?.addEventListener("click", () => {
    if (filterDialog && !filterDialog.open) filterDialog.showModal();
  });
  filterDialog?.querySelector("[data-close-filters]")?.addEventListener("click", () => {
    filterDialog.close();
  });
  filterDialog?.addEventListener("close", () => openFilterButton?.focus());

  const filterForm = $<HTMLFormElement>("#catalog-filters");
  const buildFilterUrl = (): string => {
    if (!filterForm) return "";
    const params = new URLSearchParams(new FormData(filterForm) as unknown as Record<string, string>);
    params.delete("page");
    for (const [key, value] of [...params.entries()]) {
      if (!value) params.delete(key);
    }
    const query = params.toString();
    return `${filterForm.action}${query ? `?${query}` : ""}`;
  };

  const renderFilterChips = () => {
    const container = $("#active-filter-chips");
    if (!container || !filterForm) return;
    const labels: Record<string, string> = {
      q: "Búsqueda",
      departamento: "Departamento",
      categoria: "Categoría",
      marca: "Marca",
      min: "Precio mín.",
      max: "Precio máx.",
      condicion: "Condición",
      disponibilidad: "Disponibilidad",
      ofertas: "Solo ofertas",
      orden: "Orden",
    };
    const chips = [...new FormData(filterForm).entries()].filter(([, value]) => Boolean(value));
    container.innerHTML = chips
      .map(([name, value]) => {
        const field = filterForm.elements.namedItem(name) as HTMLSelectElement | HTMLInputElement | null;
        const label = name.startsWith("spec_")
          ? field?.closest("label")?.firstChild?.textContent?.trim() || name.slice(5)
          : labels[name] || name;
        const display =
          field instanceof HTMLSelectElement ? field.selectedOptions?.[0]?.textContent || String(value) : String(value);
        return `<button type="button" data-remove-filter="${escapeHtml(name)}">${escapeHtml(label)}: ${escapeHtml(display)} ×</button>`;
      })
      .join("");
  };

  const loadCatalog = async (url: string, updateHistory = true) => {
    const results = $("#catalog-results");
    if (!results) return;
    const displayUrl = new URL(url, window.location.href);
    displayUrl.searchParams.delete("ajax");
    const requestUrl = new URL(displayUrl);
    requestUrl.searchParams.set("ajax", "1");
    results.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(requestUrl, { headers: { Accept: "application/json" } });
      const result = (await response.json()) as {
        html: string;
        count: number;
        products?: Array<Record<string, unknown>>;
        errors?: string[];
        error?: string;
      };
      if (!response.ok) throw new Error(result.error || "No se pudo actualizar el catálogo.");
      results.innerHTML = result.html;
      const countEl = $("#result-count");
      if (countEl) {
        countEl.textContent = `${result.count} producto${result.count === 1 ? "" : "s"} en el catálogo`;
      }
      applyCatalogView();
      options.registerProducts(result.products || []);
      options.syncFavoriteButtons();
      options.syncCompareButtons();
      options.applyFavoriteFilter();
      renderFilterChips();
      (result.errors || []).forEach((msg) => notify(msg, "warning"));
      if (updateHistory) history.pushState({}, "", `${displayUrl.pathname}${displayUrl.search}`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "No se pudo actualizar el catálogo.");
    } finally {
      results.removeAttribute("aria-busy");
    }
  };

  const viewButtons = $$<HTMLButtonElement>("[data-catalog-view]");
  let catalogView = getStore<"grid" | "list">("sr_catalog_view", "grid");
  if (catalogView !== "grid" && catalogView !== "list") catalogView = "grid";

  const applyCatalogView = () => {
    $$<HTMLElement>("#catalog-results .product-grid").forEach((grid) => {
      grid.classList.toggle("is-list-view", catalogView === "list");
    });
    viewButtons.forEach((btn) => {
      const active = btn.dataset.catalogView === catalogView;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
  };

  viewButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const selected = btn.dataset.catalogView;
      if (selected === "grid" || selected === "list") {
        catalogView = selected;
        saveStore("sr_catalog_view", catalogView);
        applyCatalogView();
      }
    });
  });
  applyCatalogView();

  filterForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    void loadCatalog(buildFilterUrl());
    filterDialog?.close();
  });

  filterForm?.addEventListener("change", (event) => {
    const target = event.target as HTMLSelectElement | HTMLInputElement;
    if (target.name === "departamento" || target.name === "categoria") {
      if (target.name === "departamento") {
        const categoryField = filterForm.elements.namedItem("categoria") as HTMLSelectElement | null;
        if (categoryField) categoryField.value = "";
      }
      filterForm.submit();
    }
  });

  $("#active-filter-chips")?.addEventListener("click", (event) => {
    const chip = (event.target as Element).closest<HTMLElement>("[data-remove-filter]");
    if (!chip || !filterForm) return;
    const fieldName = chip.dataset.removeFilter || "";
    const field = filterForm.elements.namedItem(fieldName) as HTMLInputElement | HTMLSelectElement | null;
    if (!field) return;
    if (field instanceof HTMLInputElement && field.type === "checkbox") field.checked = false;
    else field.value = "";
    if (field.name === "departamento" || field.name === "categoria") {
      filterForm.submit();
      return;
    }
    void loadCatalog(buildFilterUrl());
  });

  $("#catalog-results")?.addEventListener("click", (event) => {
    const link = (event.target as Element).closest<HTMLAnchorElement>("[data-catalog-page]");
    if (!link) return;
    event.preventDefault();
    void loadCatalog(link.href);
    const catalogNode = $("#catalogo");
    const catalogTop = (catalogNode ? catalogNode.getBoundingClientRect().top + window.scrollY : 0) - 140;
    window.scrollTo({
      top: Math.max(0, catalogTop),
      behavior: prefersReducedMotion() ? "auto" : "smooth",
    });
  });

  window.addEventListener("popstate", () => {
    if (!filterForm) return;
    const url = new URL(window.location.href);
    for (const field of filterForm.elements) {
      if (!(field instanceof HTMLInputElement || field instanceof HTMLSelectElement) || !field.name) continue;
      const value = url.searchParams.get(field.name) || "";
      if (field instanceof HTMLInputElement && field.type === "checkbox") {
        field.checked = value === field.value;
      } else {
        field.value = value;
      }
    }
    void loadCatalog(window.location.href, false);
  });
  renderFilterChips();

  // Rich accessible live search popover
  const searchForm = $<HTMLFormElement>("[data-search-form]");
  const searchInput = $<HTMLInputElement>("#header-search-input");
  const searchPopover = $("#search-popover");
  let searchTimer: number | undefined;
  let activeOptionIndex = -1;

  const closeSearchPopover = () => {
    if (!searchPopover || !searchInput) return;
    searchPopover.hidden = true;
    searchPopover.replaceChildren();
    searchInput.setAttribute("aria-expanded", "false");
    searchInput.removeAttribute("aria-activedescendant");
    activeOptionIndex = -1;
  };

  const setActiveOption = (nextIndex: number) => {
    if (!searchPopover || !searchInput) return;
    const items = $$<HTMLAnchorElement>('[role="option"]', searchPopover);
    if (!items.length) return;
    activeOptionIndex = ((nextIndex % items.length) + items.length) % items.length;
    items.forEach((item, idx) => {
      const selected = idx === activeOptionIndex;
      item.setAttribute("aria-selected", String(selected));
      item.classList.toggle("is-active", selected);
    });
    const current = items[activeOptionIndex];
    if (current.id) searchInput.setAttribute("aria-activedescendant", current.id);
  };

  searchInput?.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    const query = searchInput.value.trim();
    if (query.length < 2 || !searchPopover) {
      closeSearchPopover();
      return;
    }
    searchTimer = window.setTimeout(async () => {
      try {
        const url = new URL(searchInput.dataset.suggestionsUrl || "", window.location.href);
        url.searchParams.set("q", query);
        const response = await fetch(url);
        const result = (await response.json()) as {
          results: Array<{
            name: string;
            url: string;
            department: string;
            category: string;
            price?: string;
            sku?: string;
            available?: boolean;
          }>;
        };
        if (!response.ok) throw new Error("No se pudieron cargar sugerencias.");
        if (!result.results.length) {
          closeSearchPopover();
          return;
        }
        activeOptionIndex = -1;
        searchPopover.innerHTML = result.results
          .map(
            (item, idx) =>
              `<a id="search-opt-${idx}" role="option" aria-selected="false" class="search-suggestion-item" href="${escapeHtml(item.url)}">
                <span class="search-suggestion-main">
                  <b>${escapeHtml(item.name)}</b>
                  <small>${escapeHtml(item.department)} · ${escapeHtml(item.category)}${item.sku ? ` · ${escapeHtml(item.sku)}` : ""}</small>
                </span>
                <span class="search-suggestion-meta">
                  ${item.price ? `<strong>${money(item.price)}</strong>` : ""}
                  <small class="${item.available ? "is-available" : "is-unavailable"}">${item.available ? "Disponible" : "Consultar"}</small>
                </span>
              </a>`,
          )
          .join("");
        searchPopover.hidden = false;
        searchInput.setAttribute("aria-expanded", "true");
      } catch {
        closeSearchPopover();
      }
    }, 180);
  });

  searchInput?.addEventListener("keydown", (event) => {
    if (!searchPopover || searchPopover.hidden) return;
    const items = $$<HTMLAnchorElement>('[role="option"]', searchPopover);
    if (!items.length) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveOption(activeOptionIndex + 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveOption(activeOptionIndex <= 0 ? items.length - 1 : activeOptionIndex - 1);
    } else if (event.key === "Escape") {
      event.preventDefault();
      closeSearchPopover();
    } else if (event.key === "Enter" && activeOptionIndex >= 0 && items[activeOptionIndex]) {
      event.preventDefault();
      window.location.assign(items[activeOptionIndex].href);
    }
  });

  document.addEventListener("click", (event) => {
    if (searchForm && !searchForm.contains(event.target as Node)) {
      closeSearchPopover();
    }
  });

  // Product detail tabs
  $$("[data-product-tabs]").forEach((tabs) => {
    const tabButtons = $$<HTMLButtonElement>("[role=tab]", tabs);
    const selectTab = (button: HTMLButtonElement) => {
      tabButtons.forEach((tab) => {
        const selected = tab === button;
        tab.setAttribute("aria-selected", String(selected));
        tab.tabIndex = selected ? 0 : -1;
        const panelId = tab.getAttribute("aria-controls");
        const panel = panelId ? document.getElementById(panelId) : null;
        if (panel) panel.hidden = !selected;
      });
    };
    tabButtons.forEach((button, index) => {
      button.addEventListener("click", () => selectTab(button));
      button.addEventListener("keydown", (event) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        const offset = event.key === "ArrowRight" ? 1 : -1;
        const next = tabButtons[(index + offset + tabButtons.length) % tabButtons.length];
        selectTab(next);
        next.focus();
      });
    });
  });

  // Image gallery + zoom dialog
  const imageDialog = $<HTMLDialogElement>("#image-dialog");
  attachDialogBackdropClose(imageDialog);

  document.addEventListener("click", (event) => {
    const target = event.target as Element;
    const galleryButton = target.closest<HTMLButtonElement>("[data-gallery-image]");
    if (galleryButton) {
      const mainImage = $<HTMLImageElement>("#detail-main-image");
      if (mainImage && galleryButton.dataset.galleryImage) {
        mainImage.src = galleryButton.dataset.galleryImage;
      }
      $$<HTMLButtonElement>(".gallery-thumbs [data-gallery-image]").forEach((button) => {
        button.setAttribute("aria-current", String(button === galleryButton));
      });
    }
    const zoomTrigger = target.closest<HTMLElement>("[data-zoom-image]");
    if (zoomTrigger && imageDialog) {
      const zoomedImage = $<HTMLImageElement>("#zoomed-image");
      const sourceImg =
        zoomTrigger instanceof HTMLImageElement
          ? zoomTrigger
          : $<HTMLImageElement>("#detail-main-image");
      if (zoomedImage && sourceImg) {
        zoomedImage.src = sourceImg.src;
        zoomedImage.alt = sourceImg.alt;
        imageDialog.showModal();
      }
    }
  });

  // Review form: live char counter, photo preview + validation, accessible submit
  const reviewBody = $<HTMLTextAreaElement>("#review-body");
  const reviewCounter = $("#review-body-count");
  const updateReviewCounter = () => {
    if (reviewBody && reviewCounter) {
      reviewCounter.textContent = `${reviewBody.value.length} / 1000`;
    }
  };
  reviewBody?.addEventListener("input", () => {
    updateReviewCounter();
    setFieldError(reviewBody, "review-body-error", "");
  });

  const reviewPhoto = $<HTMLInputElement>("#review-photo");
  const reviewPhotoPreview = $<HTMLImageElement>("#review-photo-preview");
  let previewObjectUrl = "";
  const clearPhotoPreview = () => {
    if (previewObjectUrl) {
      URL.revokeObjectURL(previewObjectUrl);
      previewObjectUrl = "";
    }
    if (reviewPhotoPreview) {
      reviewPhotoPreview.hidden = true;
      reviewPhotoPreview.removeAttribute("src");
    }
  };

  reviewPhoto?.addEventListener("change", () => {
    setFieldError(reviewPhoto, "review-photo-error", "");
    clearPhotoPreview();
    const file = reviewPhoto.files?.[0];
    if (!file) return;
    if (file.size > 4 * 1024 * 1024) {
      setFieldError(reviewPhoto, "review-photo-error", "La fotografía supera el límite de 4 MB.");
      reviewPhoto.value = "";
      return;
    }
    if (!file.type.startsWith("image/")) {
      setFieldError(reviewPhoto, "review-photo-error", "Selecciona un archivo de imagen válido.");
      reviewPhoto.value = "";
      return;
    }
    if (reviewPhotoPreview) {
      previewObjectUrl = URL.createObjectURL(file);
      reviewPhotoPreview.src = previewObjectUrl;
      reviewPhotoPreview.hidden = false;
    }
  });

  $<HTMLInputElement>("#review-name")?.addEventListener("input", (event) => {
    setFieldError(event.currentTarget as HTMLInputElement, "review-name-error", "");
  });
  $<HTMLSelectElement>("#review-rating")?.addEventListener("change", (event) => {
    setFieldError(event.currentTarget as HTMLSelectElement, "review-rating-error", "");
  });

  $("#review-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    clearFormErrors(form);
    const feedback = $(".form-feedback", form);
    const nameInput = $<HTMLInputElement>("#review-name", form);
    const ratingSelect = $<HTMLSelectElement>("#review-rating", form);
    const bodyInput = $<HTMLTextAreaElement>("#review-body", form);

    let firstInvalid: HTMLElement | null = null;
    if ((nameInput?.value.trim() || "").length < 2) {
      setFieldError(nameInput, "review-name-error", "Escribe tu nombre (mínimo 2 caracteres).");
      firstInvalid = firstInvalid || nameInput;
    }
    if (!ratingSelect?.value) {
      setFieldError(ratingSelect, "review-rating-error", "Elige una calificación del 1 al 5.");
      firstInvalid = firstInvalid || ratingSelect;
    }
    if ((bodyInput?.value.trim() || "").length < 10) {
      setFieldError(bodyInput, "review-body-error", "Tu opinión debe tener al menos 10 caracteres.");
      firstInvalid = firstInvalid || bodyInput;
    }
    if (firstInvalid) {
      firstInvalid.focus();
      return;
    }

    const button = $<HTMLButtonElement>("button[type=submit], button", form);
    setButtonLoading(button, true, "Enviando opinión…");
    try {
      const response = await fetch(form.action, {
        method: "POST",
        body: new FormData(form),
        headers: {
          "X-CSRFToken": csrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
      });
      const result = (await response.json()) as { error?: string; message?: string };
      if (!response.ok) throw new Error(result.error || "No se pudo enviar la opinión.");
      if (feedback) feedback.textContent = result.message || "Opinión enviada.";
      form.reset();
      updateReviewCounter();
      clearPhotoPreview();
    } catch (error) {
      if (feedback) feedback.textContent = error instanceof Error ? error.message : "Error de conexión.";
    } finally {
      setButtonLoading(button, false);
    }
  });
}
