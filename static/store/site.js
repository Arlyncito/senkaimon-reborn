(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const getStore = (key, fallback) => {
    try {
      const value = JSON.parse(localStorage.getItem(key));
      return value ?? fallback;
    } catch {
      return fallback;
    }
  };
  const saveStore = (key, value) => {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      notify("No se pudo guardar en este navegador.");
    }
  };
  let toastTimer;
  const notify = (text) => {
    const node = $("#toast");
    if (!node) return;
    node.textContent = text;
    node.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => node.classList.remove("show"), 2600);
  };
  const productsOnPage = () => {
    const found = new Map();
    $$("[data-product-id]").forEach((node) => {
      const id = Number(node.dataset.productId);
      if (!id || found.has(id)) return;
      found.set(id, {
        id,
        name: node.dataset.name,
        sku: node.dataset.sku,
        price: Number(node.dataset.price),
        originalPrice: Number(node.dataset.originalPrice || node.dataset.price),
        stock: node.dataset.stock === "true",
        department: node.dataset.department,
        category: node.dataset.category,
        category_id: Number(node.dataset.categoryId || 0),
        required: (node.dataset.required || "").split("|").filter(Boolean),
        specs: {},
      });
    });
    return found;
  };
  const catalog = productsOnPage();
  function registerProducts(products) {
    products.forEach((product) => {
      catalog.set(Number(product.id), {
        ...product,
        category_id: Number(product.category_id || 0),
        originalPrice: Number(product.original_price || product.price),
        price: Number(product.price),
        required: product.required_fields || [],
      });
    });
  }
  try {
    const publicProducts = JSON.parse($("#component-data")?.textContent || "[]");
    registerProducts(publicProducts);
  } catch {
    notify("No se pudieron cargar los detalles del catálogo.");
  }
  const savedCart = getStore("sr_cart", []);
  let cart = Array.isArray(savedCart) ? savedCart.map((line) => ({
    ...line,
    id: Number(line.id),
    quantity: Number(line.quantity ?? line.q ?? 0),
  })) : [];
  cart.forEach((line) => {
    if (!catalog.has(line.id)) {
      catalog.set(line.id, {
        ...line,
        price: Number(line.price),
        originalPrice: Number(line.originalPrice || line.price),
        required: line.required || [],
      });
    }
  });
  const savedFavorites = getStore("sr_favorites", []);
  const savedCompare = getStore("sr_compare", []);
  const savedCompareCategories = getStore("sr_compare_categories", {});
  const storedIds = (value, limit) => Array.isArray(value)
    ? [...new Set(value.map(Number).filter((id) => Number.isSafeInteger(id) && id > 0))].slice(0, limit)
    : [];
  let favorites = storedIds(savedFavorites, 100);
  let compare = storedIds(savedCompare, 4);
  let compareCategories = savedCompareCategories && typeof savedCompareCategories === "object"
    && !Array.isArray(savedCompareCategories) ? savedCompareCategories : {};
  Object.keys(compareCategories).forEach((id) => {
    if (!compare.includes(Number(id))) delete compareCategories[id];
  });
  $$("[data-remove-compare]").forEach((button) => {
    compareCategories[button.dataset.removeCompare] = Number(button.dataset.categoryId);
  });
  saveStore("sr_compare_categories", compareCategories);
  const pageParams = new URLSearchParams(location.search);
  if (location.pathname.endsWith("/favoritos/") && pageParams.has("ids")) {
    favorites = storedIds(pageParams.get("ids").split(","), 100);
    saveStore("sr_favorites", favorites);
  }
  if (location.pathname.endsWith("/comparar/") && pageParams.has("ids")) {
    compare = storedIds(pageParams.get("ids").split(","), 4);
    saveStore("sr_compare", compare);
  }
  const money = (amount) => `$${Number(amount || 0).toFixed(2)}`;
  const cardProduct = (id) => catalog.get(Number(id));
  const csrfToken = () => {
    const value = document.cookie.split("; ").find((cookie) => cookie.startsWith("csrftoken="));
    return value ? decodeURIComponent(value.split("=")[1]) : "";
  };

  function showCart(open = true) {
    $("#cart-panel")?.classList.toggle("is-open", open);
    $(".scrim")?.classList.toggle("is-open", open);
    $("#cart-panel")?.setAttribute("aria-hidden", String(!open));
    document.body.style.overflow = open ? "hidden" : "";
  }

  function renderCart() {
    cart = cart.filter((line) => line && catalog.has(Number(line.id)) && line.quantity > 0);
    saveStore("sr_cart", cart);
    const lines = $("#cart-lines");
    if (lines) {
      lines.innerHTML = cart.length
        ? cart.map((line, index) => {
          const unitPrice = Number(line.price || 0);
          const originalPrice = Number(line.originalPrice || unitPrice);
          const image = line.image
            ? `<img src="${escapeHtml(line.image)}" alt="${escapeHtml(line.name)}" loading="lazy">`
            : '<span class="cart-line-image-placeholder" aria-hidden="true">SR</span>';
          const details = Object.entries(line.data || {}).map(([key, value]) =>
            `<small>${escapeHtml(key)}: ${escapeHtml(value)}</small>`
          ).join("");
          const discount = originalPrice > unitPrice
            ? `<small class="cart-line-discount">Ahorras ${money((originalPrice - unitPrice) * line.quantity)}</small>`
            : "";
          return `<li class="cart-line">
            <div class="cart-line-main">${image}<div class="cart-line-copy">
              <b>${escapeHtml(line.name)}</b><small>${escapeHtml(line.sku || "")}</small>
              <small>${escapeHtml(line.availability || (line.stock ? "Disponible" : "No disponible"))}</small>
              ${details}
              <div class="cart-line-controls"><button data-quantity-index="${index}" data-change="-1" aria-label="Disminuir cantidad de ${escapeHtml(line.name)}">−</button><span>${line.quantity}</span><button data-quantity-index="${index}" data-change="1" aria-label="Aumentar cantidad de ${escapeHtml(line.name)}">+</button><button class="remove-line" data-remove-index="${index}" aria-label="Eliminar ${escapeHtml(line.name)}">Eliminar</button></div>
            </div></div><div class="cart-line-pricing"><strong>${money(unitPrice * line.quantity)}</strong><small>${money(unitPrice)} c/u</small>${discount}</div>
          </li>`;
        }).join("")
        : '<li class="empty-state"><p>Tu bolsa está vacía.</p><button class="button button-dark" data-close-cart>Volver a la tienda</button></li>';
    }
    const count = cart.reduce((sum, line) => sum + line.quantity, 0);
    if ($("#cart-count")) $("#cart-count").textContent = count;
    if ($("#cart-total")) $("#cart-total").textContent = money(cart.reduce((sum, line) => sum + line.price * line.quantity, 0));
  }

  function addToCart(id, data = {}) {
    const product = cardProduct(id);
    if (!product || !product.stock) return notify("Este producto no está disponible para agregar a la bolsa.");
    const key = JSON.stringify(data);
    const existing = cart.find((line) => line.id === product.id && JSON.stringify(line.data || {}) === key);
    if (existing) existing.quantity += 1;
    else cart.push({ ...product, quantity: 1, data });
    renderCart();
    notify(`${product.name} se agregó a tu bolsa.`);
  }

  function collectOrderFields(lines) {
    const pendingFields = [];
    lines.forEach((line, lineIndex) => {
      const product = cardProduct(line.id);
      const fields = product?.order_fields?.length
        ? product.order_fields
        : (product?.required || []).map((field) => ({
          key: field, label: field, type: "text", required: true, options: [],
        }));
      fields.forEach((field) => {
        if (!Object.hasOwn(line.data, field.key)) {
          pendingFields.push({ line, lineIndex, field });
        }
      });
    });
    if (!pendingFields.length) return Promise.resolve(true);

    const dialog = $("#order-data-dialog");
    const form = $("#order-data-form");
    const container = $("#order-data-fields");
    if (!dialog || !form || !container) {
      notify("No se pudieron abrir los campos de datos del pedido.");
      return Promise.resolve(false);
    }

    container.innerHTML = pendingFields.map(({ line, lineIndex, field }) => {
      const name = `line-${lineIndex}-${field.key}`;
      const inputId = `order-data-${lineIndex}-${field.key}`;
      const required = field.required ? " required" : "";
      let control;
      if (field.type === "choice" || field.type === "boolean") {
        const options = field.type === "boolean"
          ? [{ value: "true", label: "Sí" }, { value: "false", label: "No" }]
          : (field.options || []).map((option) => ({ value: option, label: option }));
        control = `<select id="${escapeHtml(inputId)}" name="${escapeHtml(name)}"${required}><option value="">Selecciona</option>${options.map((option) => `<option value="${escapeHtml(option.value)}">${escapeHtml(option.label)}</option>`).join("")}</select>`;
      } else {
        const type = field.type === "number" ? 'type="number" min="0" step="any"' : 'type="text" maxlength="160"';
        control = `<input id="${escapeHtml(inputId)}" name="${escapeHtml(name)}" ${type}${required}>`;
      }
      return `<label class="order-data-field" for="${escapeHtml(inputId)}"><span>${escapeHtml(field.label)}${field.required ? " · Obligatorio" : " · Opcional"}</span><small>${escapeHtml(line.name)}</small>${control}${field.help_text ? `<small>${escapeHtml(field.help_text)}</small>` : ""}</label>`;
    }).join("");

    return new Promise((resolve) => {
      let settled = false;
      const finish = (value) => {
        if (settled) return;
        settled = true;
        resolve(value);
      };
      dialog.addEventListener("close", () => finish(false), { once: true });
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const values = new FormData(form);
        pendingFields.forEach(({ line, lineIndex, field }) => {
          const value = String(values.get(`line-${lineIndex}-${field.key}`) || "").trim();
          if (value) line.data[field.key] = value;
        });
        finish(true);
        dialog.close();
      }, { once: true });
      $$("[data-order-data-close]", dialog).forEach((button) => {
        button.addEventListener("click", () => dialog.close(), { once: true });
      });
      dialog.showModal();
    });
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[char]);
  }

  function toggleFavorite(id) {
    id = Number(id);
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
    notify(favorites.includes(id) ? "Guardado en favoritos." : "Quitado de favoritos.");
  }

  function applyFavoriteFilter() {
    if (location.pathname.endsWith("/favoritos/")) {
      const cards = $$(".favorites-grid .product-card");
      cards.forEach((card) => {
        card.hidden = !favorites.includes(Number(card.dataset.productId));
      });
      const visible = cards.filter((card) => !card.hidden);
      const count = $$(".collection-count, [data-favorite-count]");
      count.forEach((node) => { node.textContent = favorites.length; });
      if (!visible.length) {
        const grid = $("[data-favorites-grid]");
        if (grid) grid.innerHTML = '<div class="empty-state favorites-empty"><span class="empty-mark">♡</span><h2>Aún no tienes favoritos</h2><p>Guarda productos con el corazón para encontrarlos fácilmente después.</p><a class="button button-dark" href="/">Explorar el catálogo</a></div>';
      }
      return;
    }
    const cards = $$(".product-card");
    if (new URLSearchParams(location.search).get("favoritos") !== "1") return;
    cards.forEach((card) => {
      card.hidden = !favorites.includes(Number(card.dataset.productId));
    });
    const visible = cards.filter((card) => !card.hidden);
    const count = $("#result-count");
    if (count) count.textContent = `${visible.length} producto${visible.length === 1 ? "" : "s"} en favoritos`;
    if (!visible.length && cards.length) {
      const results = $(".catalog-results");
      if (results) results.innerHTML = '<div class="empty-state"><span class="empty-mark">♡</span><h3>Aún no guardaste favoritos.</h3><p>En el catálogo toca el corazón para guardar productos en este navegador.</p><a class="button button-dark" href="/">Explorar el catálogo</a></div>';
    }
  }

  function updateComponentLinks() {
    $$("[data-favorites-link]").forEach((link) => {
      const url = new URL(link.href, location.href);
      if (favorites.length) url.searchParams.set("ids", favorites.join(","));
      else url.searchParams.delete("ids");
      link.href = url.toString();
    });
    $$("[data-compare-link]").forEach((link) => {
      const url = new URL(link.href, location.href);
      if (compare.length) url.searchParams.set("ids", compare.join(","));
      else url.searchParams.delete("ids");
      link.href = url.toString();
    });
    $$("[data-favorite-count]").forEach((node) => {
      node.textContent = favorites.length;
      node.hidden = favorites.length === 0;
    });
    $$("[data-compare-count]").forEach((node) => {
      node.textContent = compare.length;
    });
    const bar = $(".compare-bar");
    bar?.classList.toggle("is-visible", compare.length > 0);
    syncCompareButtons();
  }

  function compareProduct(id) {
    const product = cardProduct(id);
    if (!product) return notify("No se pudo cargar la ficha de este producto.");
    if (compare.includes(product.id)) {
      compare = compare.filter((item) => item !== product.id);
    } else if (compare.length
      && Number(compareCategories[compare[0]] || cardProduct(compare[0])?.category_id) !== product.category_id) {
      return notify("Compara productos de la misma categoría.");
    } else if (compare.length >= 4) {
      return notify("Puedes comparar hasta cuatro productos a la vez.");
    } else {
      compare.push(product.id);
      compareCategories[product.id] = product.category_id;
    }
    saveStore("sr_compare", compare);
    saveStore("sr_compare_categories", compareCategories);
    updateComponentLinks();
    notify(compare.includes(product.id) ? "Añadido al comparador." : "Quitado del comparador.");
  }

  function syncFavoriteButtons() {
    $$("[data-favorite]").forEach((button) => {
      button.classList.toggle("is-favorite", favorites.includes(Number(button.dataset.favorite)));
      button.setAttribute("aria-pressed", String(favorites.includes(Number(button.dataset.favorite))));
    });
  }

  function syncCompareButtons() {
    $$("[data-compare]").forEach((button) => {
      const selected = compare.includes(Number(button.dataset.compare));
      button.classList.toggle("is-selected", selected);
      button.setAttribute("aria-pressed", String(selected));
      button.textContent = selected ? "✓ Comparando" : "⇄ Comparar";
    });
  }

  const filterDialog = $("#catalog-filter-dialog");
  const openFilterButton = $("[data-open-filters]");
  openFilterButton?.addEventListener("click", () => {
    if (filterDialog && !filterDialog.open) filterDialog.showModal();
  });
  filterDialog?.querySelector("[data-close-filters]")?.addEventListener("click", () => {
    filterDialog.close();
  });
  filterDialog?.addEventListener("click", (event) => {
    if (event.target === filterDialog) filterDialog.close();
  });
  filterDialog?.addEventListener("cancel", (event) => {
    event.preventDefault();
    filterDialog.close();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && filterDialog?.open) {
      event.preventDefault();
      filterDialog.close();
    }
  }, true);
  filterDialog?.addEventListener("close", () => openFilterButton?.focus());

  const filterForm = $("#catalog-filters");
  function buildFilterUrl() {
    if (!filterForm) return "";
    const params = new URLSearchParams(new FormData(filterForm));
    params.delete("page");
    for (const [key, value] of [...params.entries()]) {
      if (!value) params.delete(key);
    }
    const query = params.toString();
    return `${filterForm.action}${query ? `?${query}` : ""}`;
  }

  function renderFilterChips() {
    const container = $("#active-filter-chips");
    if (!container || !filterForm) return;
    const labels = {
      q: "Búsqueda", departamento: "Departamento", categoria: "Categoría",
      marca: "Marca", min: "Precio mín.", max: "Precio máx.",
      condicion: "Condición", disponibilidad: "Disponibilidad",
      ofertas: "Solo ofertas", orden: "Orden",
    };
    const chips = [...new FormData(filterForm).entries()].filter(([name, value]) => value);
    container.innerHTML = chips.map(([name, value]) => {
      const field = filterForm.elements.namedItem(name);
      const label = name.startsWith("spec_")
        ? field?.closest("label")?.firstChild?.textContent?.trim() || name.slice(5)
        : labels[name] || name;
      const display = field?.selectedOptions?.[0]?.textContent || value;
      return `<button type="button" data-remove-filter="${escapeHtml(name)}">${escapeHtml(label)}: ${escapeHtml(display)} ×</button>`;
    }).join("");
  }

  async function loadCatalog(url, updateHistory = true) {
    const results = $("#catalog-results");
    if (!results) return;
    const displayUrl = new URL(url, window.location.href);
    displayUrl.searchParams.delete("ajax");
    const requestUrl = new URL(displayUrl);
    requestUrl.searchParams.set("ajax", "1");
    results.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(requestUrl, { headers: { Accept: "application/json" } });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "No se pudo actualizar el catálogo.");
      results.innerHTML = result.html;
      $("#result-count").textContent = `${result.count} producto${result.count === 1 ? "" : "s"} en el catálogo`;
      registerProducts(result.products || []);
      syncFavoriteButtons();
      syncCompareButtons();
      applyFavoriteFilter();
      renderFilterChips();
      (result.errors || []).forEach(notify);
      if (updateHistory) history.pushState({}, "", `${displayUrl.pathname}${displayUrl.search}`);
    } catch (error) {
      notify(error.message || "No se pudo actualizar el catálogo.");
    } finally {
      results.removeAttribute("aria-busy");
    }
  }

  filterForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    loadCatalog(buildFilterUrl());
    filterDialog?.close();
  });
  filterForm?.addEventListener("change", (event) => {
    if (event.target.name === "departamento" || event.target.name === "categoria") {
      if (event.target.name === "departamento") {
        filterForm.elements.namedItem("categoria").value = "";
      }
      filterForm.submit();
    }
  });
  $("#active-filter-chips")?.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-remove-filter]");
    if (!chip || !filterForm) return;
    const field = filterForm.elements.namedItem(chip.dataset.removeFilter);
    if (!field) return;
    if (field.type === "checkbox") field.checked = false;
    else field.value = "";
    if (field.name === "departamento" || field.name === "categoria") {
      filterForm.submit();
      return;
    }
    loadCatalog(buildFilterUrl());
  });
  $("#catalog-results")?.addEventListener("click", (event) => {
    const link = event.target.closest("[data-catalog-page]");
    if (!link) return;
    event.preventDefault();
    loadCatalog(link.href);
    window.scrollTo({ top: $("#catalogo")?.offsetTop || 0, behavior: "smooth" });
  });
  window.addEventListener("popstate", () => {
    if (!filterForm) return;
    const url = new URL(window.location.href);
    for (const field of filterForm.elements) {
      if (!field.name) continue;
      const value = url.searchParams.get(field.name) || "";
      if (field.type === "checkbox") field.checked = value === field.value;
      else field.value = value;
    }
    loadCatalog(window.location.href, false);
  });
  renderFilterChips();

  const searchInput = $(".header-search input[data-suggestions-url]");
  const suggestions = $("#search-suggestions");
  let searchTimer;
  searchInput?.addEventListener("input", () => {
    clearTimeout(searchTimer);
    const query = searchInput.value.trim();
    if (query.length < 2 || !suggestions) {
      suggestions?.replaceChildren();
      return;
    }
    searchTimer = setTimeout(async () => {
      try {
        const url = new URL(searchInput.dataset.suggestionsUrl, window.location.href);
        url.searchParams.set("q", query);
        const response = await fetch(url);
        const result = await response.json();
        if (!response.ok) throw new Error("No se pudieron cargar sugerencias.");
        suggestions.innerHTML = result.results.map((item) =>
          `<option value="${escapeHtml(item.name)}" label="${escapeHtml(item.department)} · ${escapeHtml(item.category)}"></option>`
        ).join("");
      } catch {
        suggestions.replaceChildren();
      }
    }, 180);
  });

  $$("[data-product-tabs]").forEach((tabs) => {
    const tabButtons = $$("[role=tab]", tabs);
    const selectTab = (button) => {
      tabButtons.forEach((tab) => {
        const selected = tab === button;
        tab.setAttribute("aria-selected", String(selected));
        tab.tabIndex = selected ? 0 : -1;
        const panel = document.getElementById(tab.getAttribute("aria-controls"));
        if (panel) panel.hidden = !selected;
      });
    };
    tabButtons.forEach((button, index) => {
      button.addEventListener("click", () => selectTab(button));
      button.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
        event.preventDefault();
        const offset = event.key === "ArrowRight" ? 1 : -1;
        const next = tabButtons[(index + offset + tabButtons.length) % tabButtons.length];
        selectTab(next);
        next.focus();
      });
    });
  });

  async function submitReview(form) {
    const feedback = $(".form-feedback", form);
    const button = $("button[type=submit]", form) || $("button", form);
    if (button) button.disabled = true;
    try {
      const response = await fetch(form.action, {
        method: "POST",
        body: new FormData(form),
        headers: { "X-CSRFToken": csrfToken(), "X-Requested-With": "XMLHttpRequest" },
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "No se pudo enviar la opinión.");
      if (feedback) feedback.textContent = result.message;
      form.reset();
    } catch (error) {
      if (feedback) feedback.textContent = error.message || "Error de conexión.";
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function checkout() {
    if (!cart.length) return notify("Agrega algún producto a tu bolsa primero.");
    const pending = cart.map((line) => ({ ...line, data: { ...(line.data || {}) } }));
    if (!(await collectOrderFields(pending))) return;

    const customer = $("#order-name")?.value.trim() || "";
    const contactPhone = $("#order-phone")?.value.trim() || "";
    const contactEmail = $("#order-email")?.value.trim() || "";
    const contactInputs = [$("#order-name"), $("#order-phone"), $("#order-email")].filter(Boolean);
    if (contactInputs.some((input) => !input.checkValidity())) {
      contactInputs.find((input) => !input.checkValidity())?.reportValidity();
      return;
    }
    cart = pending;
    renderCart();

    const popup = window.open("", "_blank");
    if (popup) popup.opener = null;
    const button = $("#checkout");
    if (button) button.disabled = true;
    let clientToken = sessionStorage.getItem("sr_checkout_token");
    if (!clientToken) {
      clientToken = window.crypto?.randomUUID?.()
        || "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
          const value = Math.random() * 16 | 0;
          return (char === "x" ? value : value & 3 | 8).toString(16);
        });
      sessionStorage.setItem("sr_checkout_token", clientToken);
    }
    try {
      const response = await fetch("/api/pedido/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
        body: JSON.stringify({
          client_token: clientToken,
          customer,
          contact_phone: contactPhone,
          contact_email: contactEmail,
          notes: $("#order-note")?.value || "",
          items: pending.map((line) => ({ id: line.id, quantity: line.quantity, data: line.data })),
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "No se pudo registrar la solicitud.");
      if (!result.whatsapp_url) throw new Error("Se registró el pedido, pero falta preparar el enlace de WhatsApp.");
      cart = [];
      sessionStorage.removeItem("sr_checkout_token");
      renderCart();
      showCart(false);
      if (popup) popup.location.href = result.whatsapp_url;
      else window.location.href = result.whatsapp_url;
      notify(`Pedido ${result.reference} registrado; falta confirmarlo.`);
    } catch (error) {
      if (popup) popup.close();
      notify(error.message || "Error de conexión.");
    } finally {
      if (button) button.disabled = false;
    }
  }

  function initBuilder() {
    const script = $("#component-data");
    const dialog = $("#builder-dialog");
    const slots = $("#builder-slots");
    if (!script || !dialog || !slots) return;
    let products = [];
    const roles = [
      ["cpu", "Procesador"],
      ["motherboard", "Tarjeta madre"],
      ["ram", "Memoria RAM"],
      ["gpu", "Tarjeta gráfica"],
      ["storage", "Almacenamiento"],
      ["psu", "Fuente de poder"],
      ["cooling", "Refrigeración"],
      ["case", "Gabinete"],
      ["fans", "Ventiladores"],
      ["accessories", "Accesorios"],
    ];
    try {
      products = JSON.parse(script.textContent).filter(
        (product) => product.department === "components" && product.stock
      );
    } catch {
      notify("No se pudieron leer los productos del configurador.");
      return;
    }
    let loaded = false;
    let loadPromise;
    let summaryRequest = 0;
    const isMultiple = (role) => ["fans", "accessories"].includes(role);
    const getState = () => Object.fromEntries(roles.map(([role]) => {
      const select = $(`[data-builder-role="${role}"]`, slots);
      return [role, select
        ? (isMultiple(role) ? [...select.selectedOptions].map((option) => Number(option.value)) : select.value ? [Number(select.value)] : [])
        : []];
    }));
    const setState = (state) => {
      let missing = 0;
      roles.forEach(([role]) => {
        const select = $(`[data-builder-role="${role}"]`, slots);
        const values = Array.isArray(state?.[role]) ? state[role].map(String) : [];
        if (!select) return;
        const available = new Set([...select.options].map((option) => option.value));
        missing += values.filter((value) => !available.has(value)).length;
        [...select.options].forEach((option) => { option.selected = values.includes(option.value); });
      });
      return missing;
    };
    const getSelections = (state = getState()) => roles.flatMap(([role]) =>
      (state[role] || []).map((id) => ({ role, id }))
    );
    const renderSlots = () => {
      const previous = getState();
      slots.innerHTML = roles.map(([role, label], index) => {
        const choices = products.filter((product) => product.role === role && product.stock);
        const multiple = isMultiple(role);
        return `<div class="builder-slot"><label for="builder-${index}">${label}${multiple ? " (puedes elegir varios)" : ""}</label><select id="builder-${index}" data-builder-role="${role}" ${multiple ? 'multiple aria-label="' + escapeHtml(label) + ', puedes elegir varios"' : ""}>${multiple ? "" : `<option value="">Selecciona ${escapeHtml(label.toLowerCase())}</option>`}${choices.map((product) => `<option value="${product.id}">${escapeHtml(product.name)} · ${money(product.price)}</option>`).join("")}</select></div>`;
      }).join("");
      setState(previous);
    };
    const renderSummary = (result) => {
      const items = $("#builder-summary-items");
      if (items) items.innerHTML = result.items.length
        ? result.items.map((item) => `<p><span>${escapeHtml(item.role_label)} · ${escapeHtml(item.name)}</span><b>${money(item.price)}</b></p>`).join("")
        : "<p>Selecciona componentes para ver el resumen.</p>";
      const visualItems = $("#builder-visual-items");
      if (visualItems) visualItems.innerHTML = result.items.length
        ? result.items.map((item) => `<div class="builder-visual-item"><span>${escapeHtml(item.role_label)}</span><b>${escapeHtml(item.name)}</b></div>`).join("")
        : "<p>Selecciona componentes para verlos aquí.</p>";
      $("#builder-total").textContent = money(result.total);
      const compatibility = result.compatibility;
      const status = $("#builder-compatibility-status");
      if (status) {
        status.textContent = compatibility.label;
        status.dataset.status = compatibility.status;
      }
      $("#builder-power").textContent = compatibility.estimated_power_w
        ? `${compatibility.estimated_power_w} W (estimado)` : "No disponible";
      $("#builder-recommended-power").textContent = compatibility.recommended_psu_w
        ? `${compatibility.recommended_psu_w} W` : "No disponible";
      const warnings = $("#builder-warnings");
      if (warnings) warnings.innerHTML = compatibility.checks.map((check) =>
        `<p class="check-${escapeHtml(check.level)}">${escapeHtml(check.message)}</p>`
      ).join("");
    };
    const update = async () => {
      const request = ++summaryRequest;
      const selections = getSelections();
      $("#builder-summary-items").innerHTML = selections.map(({ role, id }) => {
        const product = products.find((item) => item.id === id);
        const label = roles.find(([key]) => key === role)?.[1] || role;
        return product ? `<p><span>${escapeHtml(label)} · ${escapeHtml(product.name)}</span><b>${money(product.price)}</b></p>` : "";
      }).join("") || "<p>Selecciona componentes para ver el resumen.</p>";
      try {
        const response = await fetch(dialog.dataset.summaryUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken(),
            "X-Requested-With": "XMLHttpRequest",
          },
          body: JSON.stringify({ selections }),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "No se pudo validar la configuración.");
        if (request === summaryRequest) renderSummary(result);
      } catch (error) {
        if (request !== summaryRequest) return;
        $("#builder-compatibility-status").textContent = error.message || "No se pudo validar la configuración.";
        $("#builder-compatibility-status").dataset.status = "incompatible";
        $("#builder-warnings").replaceChildren();
        $("#builder-total").textContent = "—";
      }
    };
    renderSlots();
    slots.addEventListener("change", update);
    const loadProducts = async () => {
      if (loaded) return;
      if (!loadPromise) {
        loadPromise = (async () => {
          const allProducts = [];
          let page = 1;
          do {
            const url = new URL(dialog.dataset.catalogUrl, window.location.href);
            url.searchParams.set("page", String(page));
            const response = await fetch(url, { headers: { Accept: "application/json" } });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || "No se pudo cargar el catálogo de componentes.");
            allProducts.push(...result.products);
            page = result.next;
          } while (page);
          products = allProducts.map((product) => ({
            ...product,
            id: Number(product.id),
            category_id: Number(product.category_id),
            price: Number(product.price),
            originalPrice: Number(product.original_price || product.price),
            required: product.required_fields || [],
          }));
          registerProducts(allProducts);
          renderSlots();
          const shared = new URLSearchParams(location.search).get("config");
          if (shared) {
            try {
              const sharedState = JSON.parse(shared);
              if (!sharedState || typeof sharedState !== "object" || Array.isArray(sharedState)) {
                throw new Error("La configuración compartida no es válida.");
              }
              const missing = setState(sharedState);
              if (missing) notify(`${missing} componente${missing === 1 ? "" : "s"} compartido${missing === 1 ? "" : "s"} ya no está disponible.`);
            } catch {
              notify("El enlace contiene una configuración inválida.");
            }
          }
          update();
          loaded = true;
        })();
      }
      try {
        await loadPromise;
      } finally {
        loadPromise = null;
      }
    };
    $("#builder-save")?.addEventListener("click", () => {
      const selections = getState();
      if (!getSelections(selections).length) return notify("Selecciona al menos un componente para guardar.");
      saveStore("sr_builder", selections);
      notify("Configuración guardada en este navegador.");
    });
    $("#builder-load")?.addEventListener("click", async () => {
      const saved = getStore("sr_builder", null);
      if (!saved) return notify("No hay una configuración guardada en este navegador.");
      try {
        await loadProducts();
        const missing = setState(saved);
        update();
        notify(missing
          ? `Configuración cargada; ${missing} componente${missing === 1 ? "" : "s"} ya no está disponible.`
          : "Configuración guardada cargada.");
      } catch (error) {
        notify(error.message || "No se pudo cargar la configuración guardada.");
      }
    });
    $("#builder-share")?.addEventListener("click", async () => {
      const selections = getState();
      if (!getSelections(selections).length) return notify("Selecciona componentes para compartir la configuración.");
      const url = new URL(location.href);
      url.searchParams.set("config", JSON.stringify(selections));
      try {
        await navigator.clipboard.writeText(url.toString());
        notify("Enlace copiado. Al abrirlo se recuperarán los componentes disponibles.");
      } catch {
        window.prompt("Copia este enlace para compartir la configuración:", url.toString());
      }
    });
    $("#builder-clear")?.addEventListener("click", () => {
      setState({});
      update();
    });
    $("#builder-cart")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      const selections = getSelections();
      if (!selections.length) return notify("Selecciona al menos un componente.");
      button.disabled = true;
      try {
        const response = await fetch(dialog.dataset.summaryUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken(),
            "X-Requested-With": "XMLHttpRequest",
          },
          body: JSON.stringify({ selections }),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "No se pudo validar la selección actual.");
        if (result.compatibility.status === "incompatible") {
          return notify("La configuración tiene incompatibilidades; corrígelas antes de añadirla.");
        }
        if (result.compatibility.status === "warning"
          && !window.confirm("Hay datos faltantes o advertencias de compatibilidad. ¿Deseas añadir los componentes de todas formas?")) {
          return;
        }
        registerProducts(result.items);
        result.items.forEach((item) => addToCart(item.id));
        showCart(true);
        dialog.close();
      } catch (error) {
        notify(error.message || "No se pudo validar la disponibilidad y los precios actuales.");
      } finally {
        button.disabled = false;
      }
    });
    $$("[data-open-builder]").forEach((button) => button.addEventListener("click", async () => {
      dialog.showModal();
      button.disabled = true;
      try {
        await loadProducts();
      } catch (error) {
        notify(error.message || "No se pudo cargar el catálogo de componentes.");
      } finally {
        button.disabled = false;
      }
    }));
  }

  document.addEventListener("click", (event) => {
    const target = event.target.closest("button, a");
    if (!target) return;
    if (target.matches("[data-open-cart]")) showCart(true);
    if (target.matches("[data-close-cart]")) showCart(false);
    if (target.matches("[data-add-cart]")) {
      const id = Number(target.dataset.addCart);
      const product = cardProduct(id);
      if (!product) return notify("No se pudo leer este producto.");
      addToCart(id);
    }
    if (target.matches("[data-favorite]")) {
      event.preventDefault();
      toggleFavorite(target.dataset.favorite);
    }
    if (target.matches("[data-compare]")) {
      event.preventDefault();
      compareProduct(target.dataset.compare);
    }
    if (target.matches("[data-clear-compare]")) {
      compare = [];
      compareCategories = {};
      saveStore("sr_compare", compare);
      saveStore("sr_compare_categories", compareCategories);
      updateComponentLinks();
      const url = new URL(location.href);
      url.searchParams.delete("ids");
      location.assign(url.toString());
    }
    if (target.matches("[data-remove-compare]")) {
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
    }
    if (target.matches("[data-copy-compare]")) {
      const url = new URL(location.href);
      if (compare.length) url.searchParams.set("ids", compare.join(","));
      if (navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(url.toString())
          .then(() => notify("Enlace de comparación copiado."))
          .catch(() => window.prompt("Copia este enlace:", url.toString()));
      } else {
        window.prompt("Copia este enlace:", url.toString());
      }
    }
    if (target.matches("[data-quantity-index]")) {
      const line = cart[Number(target.dataset.quantityIndex)];
      if (line) {
        const change = Number(target.dataset.change);
        if (change > 0 && line.quantity >= 99) {
          return notify("El máximo por línea es de 99 unidades.");
        }
        line.quantity += change;
        if (line.quantity < 1) cart.splice(Number(target.dataset.quantityIndex), 1);
        renderCart();
      }
    }
    if (target.matches("[data-remove-index]")) {
      cart.splice(Number(target.dataset.removeIndex), 1);
      renderCart();
    }
    if (target.matches("#checkout")) checkout();
  });
  $("#review-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    submitReview(event.currentTarget);
  });
  document.addEventListener("click", (event) => {
    const galleryButton = event.target.closest("[data-gallery-image]");
    if (galleryButton) {
      const mainImage = $("#detail-main-image");
      if (mainImage) mainImage.src = galleryButton.dataset.galleryImage;
      $$(".gallery-thumbs [data-gallery-image]").forEach((button) => {
        button.setAttribute("aria-current", String(button === galleryButton));
      });
    }
    const zoomImage = event.target.closest("[data-zoom-image]");
    if (zoomImage && $("#image-dialog") && $("#zoomed-image")) {
      $("#zoomed-image").src = zoomImage.src;
      $("#image-dialog").showModal();
    }
  });
  syncFavoriteButtons();
  updateComponentLinks();
  $("#cart-panel")?.addEventListener("click", (event) => {
    if (event.target.matches("[data-close-cart]")) showCart(false);
  });
  renderCart();
  applyFavoriteFilter();
  initBuilder();
  if (location.pathname.endsWith("/favoritos/")
    && !pageParams.has("ids") && favorites.length) {
    const url = new URL(location.href);
    url.searchParams.set("ids", favorites.join(","));
    location.replace(url.toString());
  } else if (location.pathname.endsWith("/comparar/")
    && !pageParams.has("ids") && compare.length) {
    const url = new URL(location.href);
    url.searchParams.set("ids", compare.join(","));
    location.replace(url.toString());
  }
})();
