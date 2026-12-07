import { $, $$, csrfToken, escapeHtml, getStore, money, notify, saveStore } from "../utils/dom";
import { attachDialogBackdropClose } from "../utils/dialog";
import { confirmAction } from "../utils/confirm";
import { copyToClipboard, setButtonLoading } from "../utils/forms";
import type { CartController, StoreProduct } from "./cart";

interface BuilderSummaryResult {
  items: Array<StoreProduct & { role: string; role_label: string; original_price?: string }>;
  total: string;
  compatibility: {
    status: "compatible" | "warning" | "incompatible";
    label: string;
    estimated_power_w: string | null;
    recommended_psu_w: number | null;
    checks: Array<{ level: string; code: string; message: string }>;
  };
}

export function initBuilder(
  registerProducts: (products: Array<Record<string, unknown>>) => void,
  cart: CartController,
): void {
  const script = $("#component-data");
  const rootEl = $<HTMLElement>("[data-builder-root], #builder-dialog");
  const dialog = rootEl instanceof HTMLDialogElement ? rootEl : null;
  const slots = $("#builder-slots");
  if (!script || !rootEl || !slots) return;

  if (dialog) attachDialogBackdropClose(dialog);

  const roles: Array<[string, string]> = [
    ["cpu", "Procesador"],
    ["motherboard", "Tarjeta madre"],
    ["ram", "Memoria RAM"],
    ["gpu", "Tarjeta gráfica"],
    ["storage", "Almacenamiento"],
    ["psu", "Fuente de poder"],
    ["cooling", "Refrigeración"],
    ["case", "Gabinete"],
    ["fans", "Ventiladores"],
    ["accessories", "Periféricos"],
  ];

  let products: StoreProduct[] = [];
  try {
    const parsed = JSON.parse(script.textContent || "[]") as Array<Record<string, unknown>>;
    products = parsed
      .filter(
        (product) =>
          (product.department === "components" || product.department === "peripherals") &&
          Boolean(product.stock),
      )
      .map((product) => ({
        ...(product as unknown as StoreProduct),
        id: Number(product.id),
        category_id: Number(product.category_id || 0),
        price: Number(product.price || 0),
        originalPrice: Number(product.original_price || product.price || 0),
        required: Array.isArray(product.required_fields) ? (product.required_fields as string[]) : [],
      }));
  } catch {
    notify("No se pudieron leer los productos del configurador.");
    return;
  }

  let loaded = false;
  let loadPromise: Promise<void> | null = null;
  let summaryRequest = 0;

  const isMultiple = (role: string) => role === "fans" || role === "accessories";
  const multiSelections: Record<string, number[]> = { fans: [], accessories: [] };

  const buildMultiOptionsHtml = (role: string, label: string, choices: StoreProduct[]) => {
    const selectedSet = new Set(multiSelections[role] || []);
    const placeholder = choices.length
      ? role === "accessories"
        ? "＋ Agregar periférico o accesorio…"
        : `＋ Agregar ${escapeHtml(label.toLowerCase())}…`
      : `Sin ${escapeHtml(label.toLowerCase())} disponibles`;
    const optionMarkup = (product: StoreProduct) => {
      const added = selectedSet.has(product.id);
      return `<option value="${product.id}" ${added ? "disabled" : ""}>${escapeHtml(product.name)} · ${money(product.price)}${added ? " (añadido)" : ""}</option>`;
    };
    if (role === "accessories" && choices.length) {
      const byCategory = new Map<string, StoreProduct[]>();
      choices.forEach((product) => {
        const groupLabel = product.category || "Periféricos";
        const group = byCategory.get(groupLabel) || [];
        group.push(product);
        byCategory.set(groupLabel, group);
      });
      return (
        `<option value="">${placeholder}</option>` +
        [...byCategory.entries()]
          .map(
            ([groupLabel, groupProducts]) =>
              `<optgroup label="${escapeHtml(groupLabel)}">${groupProducts.map(optionMarkup).join("")}</optgroup>`,
          )
          .join("")
      );
    }
    return `<option value="">${placeholder}</option>${choices.map(optionMarkup).join("")}`;
  };

  const syncMultiUi = (role: string) => {
    const label = roles.find(([key]) => key === role)?.[1] || role;
    const choices = products.filter((product) => product.role === role && product.stock);
    const select = $<HTMLSelectElement>(`[data-builder-add-role="${role}"]`, slots);
    if (select) {
      select.innerHTML = buildMultiOptionsHtml(role, label, choices);
      select.value = "";
    }
    const listEl = $<HTMLElement>(`[data-multi-list="${role}"]`, slots);
    if (!listEl) return;
    const selectedIds = multiSelections[role] || [];
    if (!selectedIds.length) {
      listEl.innerHTML = `<p class="builder-multi-hint">Elige de la lista y se irán sumando aquí abajo.</p>`;
      return;
    }
    listEl.innerHTML = selectedIds
      .map((id) => {
        const product = products.find((item) => item.id === id);
        if (!product) return "";
        return `<div class="builder-multi-item">
          <div class="builder-multi-item-copy">
            <span class="builder-multi-badge">${escapeHtml(product.category || label)}</span>
            <b class="builder-multi-name">${escapeHtml(product.name)}</b>
          </div>
          <div class="builder-multi-item-end">
            <strong class="builder-multi-price">${money(product.price)}</strong>
            <button type="button" class="builder-multi-remove" data-multi-remove="${escapeHtml(role)}" data-multi-id="${product.id}" aria-label="Quitar ${escapeHtml(product.name)}">×</button>
          </div>
        </div>`;
      })
      .join("");
  };

  const getState = (): Record<string, number[]> =>
    Object.fromEntries(
      roles.map(([role]) => {
        if (isMultiple(role)) {
          return [role, [...(multiSelections[role] || [])]];
        }
        const select = $<HTMLSelectElement>(`[data-builder-role="${role}"]`, slots);
        if (!select) return [role, []];
        return [role, select.value ? [Number(select.value)] : []];
      }),
    );

  const setState = (state: Record<string, unknown>): number => {
    let missing = 0;
    roles.forEach(([role]) => {
      const raw = state?.[role];
      const values = Array.isArray(raw) ? raw.map(String) : [];
      if (isMultiple(role)) {
        const availableIds = new Set(
          products
            .filter((product) => product.role === role && product.stock)
            .map((product) => String(product.id)),
        );
        const kept: number[] = [];
        values.forEach((value) => {
          if (availableIds.has(value)) {
            const num = Number(value);
            if (!kept.includes(num)) kept.push(num);
          } else {
            missing += 1;
          }
        });
        multiSelections[role] = kept;
        syncMultiUi(role);
        return;
      }
      const select = $<HTMLSelectElement>(`[data-builder-role="${role}"]`, slots);
      if (!select) return;
      const available = new Set([...select.options].map((option) => option.value));
      missing += values.filter((value) => !available.has(value)).length;
      [...select.options].forEach((option) => {
        option.selected = values.includes(option.value);
      });
    });
    return missing;
  };

  const getSelections = (state = getState()) =>
    roles.flatMap(([role]) => (state[role] || []).map((id) => ({ role, id })));

  const renderSlots = () => {
    const previous = getState();
    const hasChoices = products.some((product) => product.stock);
    const emptyBanner = !hasChoices
      ? `<p class="builder-empty-notice" role="status">No hay componentes disponibles con existencias activas en este momento. Cuando la tienda publique unidades disponibles, aparecerán en los selectores.</p>`
      : "";
    slots.innerHTML =
      emptyBanner +
      roles
        .map(([role, label], index) => {
          const choices = products.filter((product) => product.role === role && product.stock);
          const multiple = isMultiple(role);
          if (multiple) {
            return `<div class="builder-slot builder-slot-multi">
              <label for="builder-${index}">${label} <small class="builder-slot-sub">(puedes añadir varios)</small></label>
              <select id="builder-${index}" data-builder-add-role="${role}" aria-label="${escapeHtml(label)}, selecciona para añadir">
                ${buildMultiOptionsHtml(role, label, choices)}
              </select>
              <div class="builder-multi-list" data-multi-list="${role}"></div>
            </div>`;
          }
          return `<div class="builder-slot">
            <label for="builder-${index}">${label}</label>
            <select id="builder-${index}" data-builder-role="${role}">
              <option value="">${choices.length ? `Selecciona ${escapeHtml(label.toLowerCase())}` : `Sin ${escapeHtml(label.toLowerCase())} disponibles`}</option>
              ${choices.map((product) => `<option value="${product.id}">${escapeHtml(product.name)} · ${money(product.price)}</option>`).join("")}
            </select>
          </div>`;
        })
        .join("");
    setState(previous);
  };

  const renderSummary = (result: BuilderSummaryResult) => {
    const items = $("#builder-summary-items");
    if (items) {
      items.innerHTML = result.items.length
        ? result.items
            .map(
              (item) =>
                `<p class="builder-summary-row"><span class="builder-summary-name"><small>${escapeHtml(item.role_label)}</small>${escapeHtml(item.name)}</span><strong class="builder-summary-price">${money(item.price)}</strong></p>`,
            )
            .join("")
        : '<p class="builder-summary-empty">Selecciona componentes para ver el desglose.</p>';
    }

    const visualItems = $("#builder-visual-items");
    if (visualItems) {
      visualItems.innerHTML = result.items.length
        ? result.items
            .map(
              (item) =>
                `<div class="builder-visual-item"><span>${escapeHtml(item.role_label)}</span><b>${escapeHtml(item.name)}</b></div>`,
            )
            .join("")
        : "<p>Selecciona componentes para verlos aquí.</p>";
    }

    const totalEl = $("#builder-total");
    if (totalEl) totalEl.textContent = money(result.total);

    const compatibility = result.compatibility;
    const status = $("#builder-compatibility-status");
    if (status) {
      status.textContent = compatibility.label;
      status.dataset.status = compatibility.status;
    }

    const powerEl = $("#builder-power");
    if (powerEl) {
      powerEl.textContent = compatibility.estimated_power_w
        ? `${compatibility.estimated_power_w} W (estimado)`
        : "No disponible";
    }

    const recPowerEl = $("#builder-recommended-power");
    if (recPowerEl) {
      recPowerEl.textContent = compatibility.recommended_psu_w
        ? `${compatibility.recommended_psu_w} W`
        : "No disponible";
    }

    const warnings = $("#builder-warnings");
    if (warnings) {
      warnings.innerHTML = compatibility.checks
        .map((check) => `<p class="check-${escapeHtml(check.level)}">${escapeHtml(check.message)}</p>`)
        .join("");
    }

    const powerMeter = $<HTMLProgressElement>("#builder-power-meter");
    const headroomEl = $("#builder-headroom");
    const estimatedWatts = Number.parseFloat(compatibility.estimated_power_w || "0") || 0;
    const psuTarget = compatibility.recommended_psu_w || 0;
    if (powerMeter) {
      const targetMax = Math.max(1000, psuTarget || 1000);
      powerMeter.max = targetMax;
      powerMeter.value = Math.min(targetMax, Math.max(0, Math.round(estimatedWatts)));
      powerMeter.classList.toggle("is-high", estimatedWatts > 700);
    }
    if (headroomEl) {
      if (estimatedWatts > 0 && psuTarget > 0) {
        const diff = Math.round(psuTarget - estimatedWatts);
        headroomEl.textContent = diff >= 0 ? `+${diff} W margen seguro` : `${Math.abs(diff)} W excedido`;
      } else {
        headroomEl.textContent = "Sin consumo calculado";
      }
    }

    const slotByRole = new Map(result.items.map((item) => [item.role, item.name]));
    $$<HTMLElement>("[data-tower-slot]", rootEl).forEach((layer) => {
      const role = layer.dataset.towerSlot || "";
      const chosen = slotByRole.get(role);
      layer.classList.toggle("is-filled", Boolean(chosen));
      const labelNode = $("b", layer);
      if (labelNode) labelNode.textContent = chosen || "Sin elegir";
    });
  };

  const update = async () => {
    const request = ++summaryRequest;
    const selections = getSelections();
    const optimisticTotal = selections.reduce((sum, { id }) => {
      const product = products.find((item) => item.id === id);
      return sum + Number(product?.price || 0);
    }, 0);
    const totalElImmediate = $("#builder-total");
    if (totalElImmediate) totalElImmediate.textContent = money(optimisticTotal);
    const selectedByRole = new Map(
      selections
        .map(({ role, id }) => [role, products.find((item) => item.id === id)?.name || ""] as const)
        .filter(([, name]) => Boolean(name)),
    );
    $$<HTMLElement>("[data-tower-slot]", rootEl).forEach((layer) => {
      const role = layer.dataset.towerSlot || "";
      const chosen = selectedByRole.get(role);
      layer.classList.toggle("is-filled", Boolean(chosen));
      const labelNode = $("b", layer);
      if (labelNode) labelNode.textContent = chosen || "Sin elegir";
    });
    const summaryItems = $("#builder-summary-items");
    if (summaryItems) {
      summaryItems.innerHTML =
        selections
          .map(({ role, id }) => {
            const product = products.find((item) => item.id === id);
            const label = roles.find(([key]) => key === role)?.[1] || role;
            return product
              ? `<p class="builder-summary-row"><span class="builder-summary-name"><small>${escapeHtml(label)}</small>${escapeHtml(product.name)}</span><strong class="builder-summary-price">${money(product.price)}</strong></p>`
              : "";
          })
          .join("") || '<p class="builder-summary-empty">Selecciona componentes para ver el desglose.</p>';
    }

    try {
      const response = await fetch(rootEl.dataset.summaryUrl || "/api/configurador/resumen/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify({ selections }),
      });
      const result = (await response.json()) as BuilderSummaryResult & { error?: string };
      if (!response.ok) throw new Error(result.error || "No se pudo validar la configuración.");
      if (request === summaryRequest) renderSummary(result);
    } catch (error) {
      if (request !== summaryRequest) return;
      const status = $("#builder-compatibility-status");
      if (status) {
        status.textContent = error instanceof Error ? error.message : "No se pudo validar la configuración.";
        status.dataset.status = "incompatible";
      }
      $("#builder-warnings")?.replaceChildren();
      const totalEl = $("#builder-total");
      if (totalEl) totalEl.textContent = "—";
    }
  };

  renderSlots();
  slots.addEventListener("change", (event) => {
    const target = event.target as HTMLElement | null;
    if (target instanceof HTMLSelectElement && target.dataset.builderAddRole) {
      const role = target.dataset.builderAddRole;
      const id = Number(target.value);
      if (id > 0) {
        const list = multiSelections[role] || (multiSelections[role] = []);
        if (!list.includes(id)) list.push(id);
        syncMultiUi(role);
      }
    }
    void update();
  });
  slots.addEventListener("click", (event) => {
    const removeBtn = (event.target as HTMLElement | null)?.closest<HTMLButtonElement>("[data-multi-remove]");
    if (!removeBtn) return;
    const role = removeBtn.dataset.multiRemove || "";
    const id = Number(removeBtn.dataset.multiId);
    if (!role || !id) return;
    multiSelections[role] = (multiSelections[role] || []).filter((item) => item !== id);
    syncMultiUi(role);
    void update();
  });

  const loadProducts = async () => {
    if (loaded) return;
    if (!loadPromise) {
      loadPromise = (async () => {
        const allProducts: Array<Record<string, unknown>> = [];
        let page: number | null = 1;
        do {
          const url = new URL(rootEl.dataset.catalogUrl || "/api/catalogo/componentes/", window.location.href);
          url.searchParams.set("page", String(page));
          const response = await fetch(url, { headers: { Accept: "application/json" } });
          const result = (await response.json()) as {
            next: number | null;
            products: Array<Record<string, unknown>>;
            error?: string;
          };
          if (!response.ok) throw new Error(result.error || "No se pudo cargar el catálogo de componentes.");
          allProducts.push(...result.products);
          page = result.next;
        } while (page);

        products = allProducts.map((product) => ({
          ...(product as unknown as StoreProduct),
          id: Number(product.id),
          category_id: Number(product.category_id || 0),
          price: Number(product.price || 0),
          originalPrice: Number(product.original_price || product.price || 0),
          required: Array.isArray(product.required_fields) ? (product.required_fields as string[]) : [],
        }));
        registerProducts(allProducts);
        const preservedState = getState();
        renderSlots();
        setState(preservedState);

        const shared = new URLSearchParams(location.search).get("config");
        if (shared) {
          try {
            const sharedState = JSON.parse(shared) as Record<string, unknown>;
            if (!sharedState || typeof sharedState !== "object" || Array.isArray(sharedState)) {
              throw new Error("La configuración compartida no es válida.");
            }
            const missing = setState(sharedState);
            if (missing) {
              notify(`${missing} componente${missing === 1 ? "" : "s"} compartido${missing === 1 ? "" : "s"} ya no está disponible.`);
            }
          } catch {
            notify("El enlace contiene una configuración inválida.");
          }
        }
        await update();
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
    if (!getSelections(selections).length) {
      notify("Selecciona al menos un componente para guardar.", "warning");
      return;
    }
    saveStore("sr_builder", selections);
    notify("Configuración guardada en este navegador.", "success");
  });

  $("#builder-load")?.addEventListener("click", async () => {
    const saved = getStore<Record<string, unknown> | null>("sr_builder", null);
    if (!saved) {
      notify("No hay una configuración guardada en este navegador.", "warning");
      return;
    }
    try {
      await loadProducts();
      const missing = setState(saved);
      await update();
      notify(
        missing
          ? `Configuración cargada; ${missing} componente${missing === 1 ? "" : "s"} ya no está disponible.`
          : "Configuración guardada cargada.",
        missing ? "warning" : "success",
      );
    } catch (error) {
      notify(error instanceof Error ? error.message : "No se pudo cargar la configuración guardada.", "error");
    }
  });

  $("#builder-share")?.addEventListener("click", async () => {
    const selections = getState();
    if (!getSelections(selections).length) {
      notify("Selecciona componentes para compartir la configuración.", "warning");
      return;
    }
    const url = new URL(location.href);
    url.searchParams.set("config", JSON.stringify(selections));
    await copyToClipboard(
      url.toString(),
      "Enlace copiado. Al abrirlo se recuperarán los componentes disponibles.",
      (msg) => notify(msg, "success"),
    );
  });

  $("#builder-clear")?.addEventListener("click", async () => {
    if (getSelections().length > 0) {
      const confirmed = await confirmAction("¿Vaciar todos los componentes seleccionados de tu ensamble?");
      if (!confirmed) return;
    }
    setState({});
    void update();
    notify("Configuración limpiada.", "info");
  });

  $("#builder-cart")?.addEventListener("click", async (event) => {
    const button = event.currentTarget as HTMLButtonElement;
    const selections = getSelections();
    if (!selections.length) {
      notify("Selecciona al menos un componente.", "warning");
      return;
    }
    setButtonLoading(button, true, "Validando selección…");
    try {
      const response = await fetch(rootEl.dataset.summaryUrl || "/api/configurador/resumen/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify({ selections }),
      });
      const result = (await response.json()) as BuilderSummaryResult & { error?: string };
      if (!response.ok) throw new Error(result.error || "No se pudo validar la selección actual.");
      if (result.compatibility.status === "incompatible") {
        notify("La configuración tiene incompatibilidades; corrígelas antes de añadirla.", "error");
        return;
      }
      if (result.compatibility.status === "warning") {
        const proceed = await confirmAction(
          "Hay datos faltantes o advertencias de compatibilidad. ¿Deseas añadir los componentes a tu bolsa de todas formas?",
        );
        if (!proceed) return;
      }
      registerProducts(result.items as unknown as Array<Record<string, unknown>>);
      result.items.forEach((item) => cart.addToCart(item.id));
      cart.showCart(true);
      if (dialog?.open) dialog.close();
    } catch (error) {
      notify(error instanceof Error ? error.message : "No se pudo validar la disponibilidad y los precios actuales.");
    } finally {
      setButtonLoading(button, false);
    }
  });

  const openBuilderView = async () => {
    if (dialog && !dialog.open) dialog.showModal();
    try {
      await loadProducts();
    } catch (error) {
      notify(error instanceof Error ? error.message : "No se pudo cargar el catálogo de componentes.");
    }
  };

  $$<HTMLButtonElement>("[data-open-builder]").forEach((button) => {
    button.addEventListener("click", () => {
      void openBuilderView();
    });
  });

  if (rootEl.dataset.autoOpen === "true") {
    void openBuilderView();
  }
}
