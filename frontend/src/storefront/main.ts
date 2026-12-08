import { $, $$, csrfToken, getStore, initDismissibleMessages, notify, prefersReducedMotion, saveStore } from "../utils/dom";
import { confirmAction } from "../utils/confirm";
import { copyToClipboard } from "../utils/forms";
import { initAccountExperience } from "./account";
import { CartController, type StoreProduct } from "./cart";
import { initBuilder } from "./builder";
import { initCatalogAndProduct } from "./catalog";
import { openDigitalCheckout } from "./digitalCheckout";
import { initDirectTopUp } from "./topup";

function collectCatalog(): Map<number, StoreProduct> {
  const found = new Map<number, StoreProduct>();
  $$<HTMLElement>("[data-product-id]").forEach((node) => {
    const id = Number(node.dataset.productId);
    if (!id || found.has(id)) return;
    found.set(id, {
      id,
      name: node.dataset.name || "",
      sku: node.dataset.sku || "",
      price: Number(node.dataset.price || 0),
      originalPrice: Number(node.dataset.originalPrice || node.dataset.price || 0),
      stock: node.dataset.stock === "true",
      department: node.dataset.department || "",
      category: node.dataset.category || "",
      category_id: Number(node.dataset.categoryId || 0),
      required: (node.dataset.required || "").split("|").filter(Boolean),
      specs: {},
    });
  });
  return found;
}

const catalog = collectCatalog();

function registerProducts(products: Array<Record<string, unknown>>): void {
  products.forEach((product) => {
    catalog.set(Number(product.id), {
      ...(product as unknown as StoreProduct),
      id: Number(product.id),
      category_id: Number(product.category_id || 0),
      originalPrice: Number(product.original_price || product.price || 0),
      price: Number(product.price || 0),
      required: Array.isArray(product.required_fields) ? (product.required_fields as string[]) : [],
    });
  });
}

try {
  const publicProducts = JSON.parse($("#component-data")?.textContent || "[]") as Array<
    Record<string, unknown>
  >;
  registerProducts(publicProducts);
} catch {
  notify("No se pudieron cargar los detalles del catálogo.");
}

const storedIds = (value: unknown, limit: number): number[] =>
  Array.isArray(value)
    ? [...new Set(value.map(Number).filter((id) => Number.isSafeInteger(id) && id > 0))].slice(0, limit)
    : [];

let favorites = storedIds(getStore("sr_favorites", []), 100);
let compare = storedIds(getStore("sr_compare", []), 4);
const savedCompareCategories = getStore<Record<string, number>>("sr_compare_categories", {});
const compareCategories: Record<string, number> =
  savedCompareCategories && typeof savedCompareCategories === "object" && !Array.isArray(savedCompareCategories)
    ? savedCompareCategories
    : {};

Object.keys(compareCategories).forEach((id) => {
  if (!compare.includes(Number(id))) delete compareCategories[id];
});
$$<HTMLElement>("[data-remove-compare]").forEach((button) => {
  compareCategories[button.dataset.removeCompare || ""] = Number(button.dataset.categoryId);
});
saveStore("sr_compare_categories", compareCategories);

const pageParams = new URLSearchParams(location.search);
if (location.pathname.endsWith("/favoritos/") && pageParams.has("ids")) {
  favorites = storedIds((pageParams.get("ids") || "").split(","), 100);
  saveStore("sr_favorites", favorites);
}
if (location.pathname.endsWith("/comparar/") && pageParams.has("ids")) {
  compare = storedIds((pageParams.get("ids") || "").split(","), 4);
  saveStore("sr_compare", compare);
}

function syncFavoriteButtons(): void {
  $$<HTMLElement>("[data-favorite]").forEach((button) => {
    const isFav = favorites.includes(Number(button.dataset.favorite));
    button.classList.toggle("is-favorite", isFav);
    button.setAttribute("aria-pressed", String(isFav));
  });
}

function syncCompareButtons(): void {
  $$<HTMLElement>("[data-compare]").forEach((button) => {
    const selected = compare.includes(Number(button.dataset.compare));
    button.classList.toggle("is-selected", selected);
    button.setAttribute("aria-pressed", String(selected));
    const labelEl = $("[data-compare-label]", button);
    if (labelEl) {
      labelEl.textContent = selected ? "Comparando" : "Comparar";
    } else {
      button.textContent = selected ? "Comparando" : "Comparar";
    }
  });
}

function updateComponentLinks(): void {
  $$<HTMLAnchorElement>("[data-favorites-link]").forEach((link) => {
    const url = new URL(link.href, location.href);
    if (favorites.length) url.searchParams.set("ids", favorites.join(","));
    else url.searchParams.delete("ids");
    link.href = url.toString();
  });
  $$<HTMLAnchorElement>("[data-compare-link]").forEach((link) => {
    const url = new URL(link.href, location.href);
    if (compare.length) url.searchParams.set("ids", compare.join(","));
    else url.searchParams.delete("ids");
    link.href = url.toString();
  });
  $$<HTMLElement>("[data-favorite-count]").forEach((node) => {
    node.textContent = String(favorites.length);
    node.hidden = favorites.length === 0;
  });
  $$<HTMLElement>("[data-compare-count]").forEach((node) => {
    node.textContent = String(compare.length);
  });
  $(".compare-bar")?.classList.toggle("is-visible", compare.length > 0);
  syncCompareButtons();
}

function applyFavoriteFilter(): void {
  if (location.pathname.endsWith("/favoritos/")) {
    const cards = $$<HTMLElement>(".favorites-grid .product-card");
    cards.forEach((card) => {
      card.hidden = !favorites.includes(Number(card.dataset.productId));
    });
    const visible = cards.filter((card) => !card.hidden);
    $$("[data-favorite-count], .collection-count").forEach((node) => {
      node.textContent = String(favorites.length);
    });
    const hasVisible = visible.length > 0;
    const addAllBtn = $("[data-favorites-add-all]");
    const copyFavBtn = $("[data-copy-favorites]");
    if (addAllBtn) addAllBtn.hidden = !hasVisible;
    if (copyFavBtn) copyFavBtn.hidden = !hasVisible;
    if (!hasVisible) {
      const grid = $("[data-favorites-grid]");
      if (grid) {
        grid.innerHTML =
          '<div class="empty-state favorites-empty"><span class="empty-mark" aria-hidden="true"><svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 20.5 4.9 13.8a4.7 4.7 0 0 1 6.7-6.6L12 7.6l.4-.4a4.7 4.7 0 0 1 6.7 6.6z"/></svg></span><h2>Aún no tienes favoritos guardados</h2><p>Marca productos con el corazón mientras exploras para compararlos y retomarlos después.</p><a class="button button-volt" href="/catalogo/">Explorar catálogo</a></div>';
      }
    }
    return;
  }
  const cards = $$<HTMLElement>("#catalog-results .product-card");
  if (new URLSearchParams(location.search).get("favoritos") !== "1") return;
  cards.forEach((card) => {
    card.hidden = !favorites.includes(Number(card.dataset.productId));
  });
  const visible = cards.filter((card) => !card.hidden);
  const count = $("#result-count");
  if (count) count.textContent = `${visible.length} producto${visible.length === 1 ? "" : "s"} en favoritos`;
  if (!visible.length && cards.length) {
    const results = $("#catalog-results");
    if (results) {
      results.innerHTML =
        '<div class="empty-state"><span class="empty-mark" aria-hidden="true"><svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 20.5 4.9 13.8a4.7 4.7 0 0 1 6.7-6.6L12 7.6l.4-.4a4.7 4.7 0 0 1 6.7 6.6z"/></svg></span><h3>No hay favoritos en esta selección.</h3><p>En el catálogo toca el corazón para guardar piezas y verlas filtradas aquí.</p><a class="button button-volt" href="/catalogo/">Explorar catálogo</a></div>';
    }
  }
}

function syncAccountFavorites(pushLocal: boolean): void {
  const endpoint = $<HTMLAnchorElement>("[data-account-favorites-url]")?.dataset.accountFavoritesUrl;
  if (!endpoint) return;
  if (pushLocal) {
    void fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken(),
      },
      body: JSON.stringify({ favorites }),
    }).catch(() => {});
    return;
  }
  void fetch(endpoint, { headers: { Accept: "application/json" } })
    .then((res) => (res.ok ? res.json() : null))
    .then((data: { authenticated?: boolean; favorites?: number[] } | null) => {
      if (!data?.authenticated || !Array.isArray(data.favorites)) return;
      const merged = [...new Set([...favorites, ...data.favorites])].slice(0, 100);
      if (merged.length !== favorites.length || merged.some((id, idx) => id !== favorites[idx])) {
        favorites = merged;
        saveStore("sr_favorites", favorites);
        syncFavoriteButtons();
        updateComponentLinks();
        applyFavoriteFilter();
      }
      if (merged.length > data.favorites.length) {
        syncAccountFavorites(true);
      }
    })
    .catch(() => {});
}

function toggleFavorite(idRaw: string | undefined): void {
  const id = Number(idRaw);
  favorites = favorites.includes(id) ? favorites.filter((item) => item !== id) : [...favorites, id];
  saveStore("sr_favorites", favorites);
  if (location.pathname.endsWith("/favoritos/")) {
    const url = new URL(location.href);
    if (favorites.length) url.searchParams.set("ids", favorites.join(","));
    else url.searchParams.delete("ids");
    history.replaceState({}, "", `${url.pathname}${url.search}`);
  }
  syncFavoriteButtons();
  updateComponentLinks();
  applyFavoriteFilter();
  syncAccountFavorites(true);
  notify(
    favorites.includes(id) ? "Guardado en favoritos." : "Quitado de favoritos.",
    favorites.includes(id) ? "success" : "info",
  );
}

function compareProduct(idRaw: string | undefined): void {
  const product = catalog.get(Number(idRaw));
  if (!product) {
    notify("No se pudo cargar la ficha de este producto.", "error");
    return;
  }
  if (compare.includes(product.id)) {
    compare = compare.filter((item) => item !== product.id);
  } else if (
    compare.length &&
    Number(compareCategories[compare[0]] || catalog.get(compare[0])?.category_id) !== product.category_id
  ) {
    notify("Solo puedes comparar productos de la misma categoría.", "warning");
    return;
  } else if (compare.length >= 4) {
    notify("Puedes comparar hasta cuatro productos a la vez.", "warning");
    return;
  } else {
    compare.push(product.id);
    compareCategories[product.id] = product.category_id;
  }
  saveStore("sr_compare", compare);
  saveStore("sr_compare_categories", compareCategories);
  updateComponentLinks();
  notify(
    compare.includes(product.id) ? "Añadido al comparador." : "Quitado del comparador.",
    compare.includes(product.id) ? "success" : "info",
  );
}

const cart = new CartController(catalog);
cart.init();
initAccountExperience();

document.addEventListener("click", (event) => {
  const target = (event.target as Element).closest<HTMLElement>("button, a");
  if (!target) return;

  if (target.matches("[data-open-cart]")) {
    cart.showCart(true);
  } else if (target.matches("[data-close-cart]")) {
    cart.showCart(false);
  } else if (target.matches("[data-add-cart]")) {
    const id = Number(target.dataset.addCart);
    const product = catalog.get(id);
    if (!product) {
      notify("No se pudo leer este producto.");
      return;
    }
    if (product.department === "gaming-digital") {
      void openDigitalCheckout({ product, quantity: 1 });
      return;
    }
    cart.addToCart(id);
  } else if (target.matches("[data-direct-digital-buy]")) {
    const id = Number(target.dataset.directDigitalBuy);
    const product = catalog.get(id);
    if (!product) {
      notify("No se pudo leer este producto digital.", "error");
      return;
    }
    void openDigitalCheckout({ product, quantity: 1 });
  } else if (target.matches("[data-favorite]")) {
    event.preventDefault();
    toggleFavorite(target.dataset.favorite);
  } else if (target.matches("[data-compare]")) {
    event.preventDefault();
    compareProduct(target.dataset.compare);
  } else if (target.matches("[data-clear-compare]")) {
    if (compare.length >= 2) {
      void confirmAction("¿Vaciar toda la comparativa actual?").then((confirmed) => {
        if (!confirmed) return;
        compare = [];
        Object.keys(compareCategories).forEach((k) => delete compareCategories[k]);
        saveStore("sr_compare", compare);
        saveStore("sr_compare_categories", compareCategories);
        updateComponentLinks();
        const url = new URL(location.href);
        url.searchParams.delete("ids");
        location.assign(url.toString());
      });
      return;
    }
    compare = [];
    Object.keys(compareCategories).forEach((k) => delete compareCategories[k]);
    saveStore("sr_compare", compare);
    saveStore("sr_compare_categories", compareCategories);
    updateComponentLinks();
    const url = new URL(location.href);
    url.searchParams.delete("ids");
    location.assign(url.toString());
  } else if (target.matches("[data-remove-compare]")) {
    const id = Number(target.dataset.removeCompare);
    compare = compare.filter((item) => item !== id);
    delete compareCategories[id];
    saveStore("sr_compare", compare);
    saveStore("sr_compare_categories", compareCategories);
    updateComponentLinks();
    const url = new URL(location.href);
    if (compare.length) url.searchParams.set("ids", compare.join(","));
    else url.searchParams.delete("ids");
    location.assign(url.toString());
  } else if (target.matches("[data-copy-compare]")) {
    const url = new URL(location.href);
    if (compare.length) url.searchParams.set("ids", compare.join(","));
    void copyToClipboard(url.toString(), "Enlace de comparación copiado.", notify);
  } else if (target.matches("[data-copy-favorites]")) {
    const url = new URL(location.href);
    if (favorites.length) url.searchParams.set("ids", favorites.join(","));
    void copyToClipboard(url.toString(), "Enlace de favoritos copiado.", notify);
  } else if (target.matches("[data-favorites-add-all]")) {
    const visibleIds = $$<HTMLElement>(".favorites-grid .product-card")
      .filter((card) => !card.hidden)
      .map((card) => Number(card.dataset.productId));
    let added = 0;
    visibleIds.forEach((id) => {
      if (catalog.get(id)?.stock) {
        cart.addToCart(id);
        added += 1;
      }
    });
    if (added > 0) {
      notify(`${added} producto${added === 1 ? "" : "s"} disponible${added === 1 ? "" : "s"} añadido${added === 1 ? "" : "s"} a tu bolsa.`);
      cart.showCart(true);
    } else {
      notify("No hay favoritos disponibles para agregar en este momento.");
    }
  } else if (target.matches("[data-quantity-index]")) {
    cart.adjustQuantity(Number(target.dataset.quantityIndex), Number(target.dataset.change));
  } else if (target.matches("[data-remove-index]")) {
    cart.removeLine(Number(target.dataset.removeIndex));
  }
});

$<HTMLInputElement>("[data-compare-diff-only]")?.addEventListener("change", (event) => {
  const onlyDiffs = (event.currentTarget as HTMLInputElement).checked;
  $$<HTMLTableRowElement>(".compare-table tbody tr").forEach((row) => {
    row.hidden = onlyDiffs && !row.classList.contains("compare-diff-row");
  });
});

initDismissibleMessages();
initCatalogAndProduct({
  registerProducts,
  syncFavoriteButtons,
  syncCompareButtons,
  applyFavoriteFilter,
});
initBuilder(registerProducts, cart);
initDirectTopUp();
syncFavoriteButtons();
updateComponentLinks();
applyFavoriteFilter();
syncAccountFavorites(false);

// Accessible Catalog Mega-Menu
const megaTrigger = $<HTMLButtonElement>("[data-megamenu-trigger]");
const megaPanel = $("#nav-megamenu");
const setMegaMenu = (open: boolean) => {
  if (!megaTrigger || !megaPanel) return;
  megaPanel.hidden = !open;
  megaTrigger.setAttribute("aria-expanded", String(open));
  megaTrigger.classList.toggle("is-open", open);
};
megaTrigger?.addEventListener("click", (event) => {
  event.stopPropagation();
  const isOpen = megaTrigger.getAttribute("aria-expanded") === "true";
  setMegaMenu(!isOpen);
});
document.addEventListener("click", (event) => {
  if (!megaPanel || megaPanel.hidden) return;
  const target = event.target as Node;
  if (!megaPanel.contains(target) && target !== megaTrigger && !megaTrigger?.contains(target)) {
    setMegaMenu(false);
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && megaPanel && !megaPanel.hidden) {
    setMegaMenu(false);
    megaTrigger?.focus();
    return;
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    const search = $<HTMLInputElement>("#header-search-input");
    if (search) {
      event.preventDefault();
      search.focus();
      search.select();
    }
  }
});

// Dynamic ZOOM / MRW agency labels across profile settings and checkout
const bindCarrierLabelSync = (
  carrierInputs: HTMLInputElement[],
  agencyLabel: HTMLElement | null,
  agencyInput: HTMLInputElement | null,
) => {
  if (!carrierInputs.length) return;
  const syncCopy = () => {
    const selected = carrierInputs.find((input) => input.checked)?.value || "";
    if (agencyLabel) {
      agencyLabel.textContent =
        selected === "mrw"
          ? "Dirección de la agencia MRW más cercana *"
          : selected === "zoom"
            ? "Dirección de la agencia ZOOM más cercana *"
            : "Dirección de la agencia ZOOM / MRW más cercana *";
    }
    if (agencyInput) {
      agencyInput.placeholder =
        selected === "mrw"
          ? "Ej. Agencia MRW Altamira, Av. San Juan Bosco, Caracas"
          : "Ej. Agencia ZOOM Chacaíto, Caracas";
    }
  };
  carrierInputs.forEach((input) => input.addEventListener("change", syncCopy));
  syncCopy();
};

bindCarrierLabelSync(
  $$<HTMLInputElement>('.perfil-form-stack input[name="preferred_carrier"], .account-form input[name="preferred_carrier"]'),
  $("#account-agency-label"),
  $<HTMLInputElement>('.perfil-form-stack input[name="preferred_agency"], .account-form input[name="preferred_agency"]'),
);
bindCarrierLabelSync(
  $$<HTMLInputElement>('#cart-checkout-form input[name="shipping_carrier"]'),
  $("#checkout-agency-label"),
  $<HTMLInputElement>("#order-shipping-agency"),
);

// Subtle viewport scroll reveal (respects reduced motion)
const revealNodes = $$<HTMLElement>("[data-reveal]");
if (revealNodes.length) {
  if (prefersReducedMotion() || typeof IntersectionObserver === "undefined") {
    revealNodes.forEach((node) => node.classList.add("is-revealed"));
  } else {
    const revealObserver = new IntersectionObserver(
      (entries, observer) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          (entry.target as HTMLElement).classList.add("is-revealed");
          observer.unobserve(entry.target);
        });
      },
      { threshold: 0.08, rootMargin: "0px 0px -24px 0px" },
    );
    revealNodes.forEach((node) => revealObserver.observe(node));
  }
}

if (location.pathname.endsWith("/favoritos/") && !pageParams.has("ids") && favorites.length) {
  const url = new URL(location.href);
  url.searchParams.set("ids", favorites.join(","));
  location.replace(url.toString());
} else if (location.pathname.endsWith("/comparar/") && !pageParams.has("ids") && compare.length) {
  const url = new URL(location.href);
  url.searchParams.set("ids", compare.join(","));
  location.replace(url.toString());
}
