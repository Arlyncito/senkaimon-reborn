import { $, $$, csrfToken, escapeHtml, getStore, money, notify, saveStore } from "../utils/dom";
import { attachDialogBackdropClose, handleFocusTrap } from "../utils/dialog";
import { clearFormErrors, setButtonLoading, setFieldError } from "../utils/forms";
import { openDigitalCheckout, promptGuestBenefitsBeforeCheckout } from "./digitalCheckout";

export interface OrderFieldDef {
  key: string;
  label: string;
  type: string;
  required: boolean;
  options?: string[];
  help_text?: string;
}

export interface StoreProduct {
  id: number;
  name: string;
  sku: string;
  price: number;
  originalPrice: number;
  stock: boolean;
  department: string;
  category: string;
  category_id: number;
  required: string[];
  order_fields?: OrderFieldDef[];
  image?: string;
  availability?: string;
  role?: string | null;
  specs?: Record<string, unknown>;
}

export interface CartLine extends StoreProduct {
  quantity: number;
  data: Record<string, string>;
}

export class CartController {
  private cart: CartLine[] = [];
  private lastFocusedTrigger: HTMLElement | null = null;
  private readonly catalog: Map<number, StoreProduct>;
  private appliedCouponCode = "";
  private appliedCouponDiscount = 0;

  constructor(catalog: Map<number, StoreProduct>) {
    this.catalog = catalog;
    const saved = getStore<unknown[]>("sr_cart", []);
    if (Array.isArray(saved)) {
      this.cart = saved
        .filter((line): line is Record<string, unknown> => Boolean(line && typeof line === "object"))
        .map((line) => ({
          ...(line as unknown as CartLine),
          id: Number(line.id),
          quantity: Number(line.quantity ?? line.q ?? 0),
          price: Number(line.price || 0),
          originalPrice: Number(line.originalPrice || line.price || 0),
          required: Array.isArray(line.required) ? (line.required as string[]) : [],
          data: line.data && typeof line.data === "object" ? (line.data as Record<string, string>) : {},
        }))
        .filter((line) => line.department !== "gaming-digital");
    }
    for (const line of this.cart) {
      if (!this.catalog.has(line.id)) {
        this.catalog.set(line.id, { ...line });
      }
    }
  }

  init(): void {
    const panel = $("#cart-panel");
    const orderDialog = $<HTMLDialogElement>("#order-data-dialog");
    attachDialogBackdropClose(orderDialog);

    panel?.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        this.showCart(false);
        return;
      }
      handleFocusTrap(panel, event);
    });

    const checkoutForm = $<HTMLFormElement>("#cart-checkout-form");
    checkoutForm?.addEventListener("submit", (event) => {
      event.preventDefault();
      void this.checkout();
    });

    [
      ["#order-first-name", "order-first-name-error"],
      ["#order-last-name", "order-last-name-error"],
      ["#order-cedula", "order-cedula-error"],
      ["#order-phone", "order-phone-error"],
      ["#order-email", "order-email-error"],
      ["#order-shipping-agency", "order-shipping-agency-error"],
    ].forEach(([selector, errorId]) => {
      $<HTMLInputElement>(selector)?.addEventListener("input", (event) => {
        setFieldError(event.currentTarget as HTMLInputElement, errorId, "");
      });
    });

    const proceedToCheckoutStep = async () => {
      if (!this.cart.length) {
        notify("Agrega al menos un producto antes de continuar.");
        return;
      }
      const allowed = await promptGuestBenefitsBeforeCheckout();
      if (!allowed) return;
      this.setStep("checkout");
      $("#order-first-name")?.focus();
    };

    $$<HTMLButtonElement>("[data-cart-step-tab]").forEach((tab) => {
      tab.addEventListener("click", () => {
        if (tab.dataset.cartStepTab === "checkout") {
          void proceedToCheckoutStep();
          return;
        }
        this.setStep("bag");
      });
    });
    $("[data-cart-continue]")?.addEventListener("click", () => {
      void proceedToCheckoutStep();
    });
    $("[data-cart-back]")?.addEventListener("click", () => {
      this.setStep("bag");
    });

    $("[data-cart-success-reset]")?.addEventListener("click", () => {
      const successBox = $("#cart-success");
      if (successBox) successBox.hidden = true;
      this.setStep("bag");
      this.showCart(false);
    });

    const couponFieldWrap = $<HTMLElement>(".cart-coupon-field");
    const couponInput = $<HTMLInputElement>("#order-coupon-input");
    const applyCouponBtn = $<HTMLButtonElement>("#apply-coupon-btn");
    const couponStatus = $("#order-coupon-status");

    couponInput?.addEventListener("input", () => {
      if (this.appliedCouponCode && couponInput.value.trim().toUpperCase() !== this.appliedCouponCode) {
        this.appliedCouponCode = "";
        this.appliedCouponDiscount = 0;
        if (couponStatus) {
          couponStatus.hidden = true;
          couponStatus.textContent = "";
          couponStatus.classList.remove("is-valid", "is-error");
        }
        this.render();
      }
    });

    applyCouponBtn?.addEventListener("click", async () => {
      const validateUrl = couponFieldWrap?.dataset.couponValidateUrl || "/api/perfil/validar-cupon/";
      const rawCode = couponInput?.value.trim().toUpperCase() || "";
      if (!rawCode) {
        this.appliedCouponCode = "";
        this.appliedCouponDiscount = 0;
        if (couponStatus) {
          couponStatus.hidden = false;
          couponStatus.classList.remove("is-valid");
          couponStatus.classList.add("is-error");
          couponStatus.textContent = "Ingresa un código de cupón.";
        }
        this.render();
        return;
      }
      const subtotalAfterTier = this.computeAfterTierTotal();
      setButtonLoading(applyCouponBtn, true, "…");
      try {
        const res = await fetch(validateUrl, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken(),
          },
          body: JSON.stringify({ code: rawCode, subtotal: subtotalAfterTier.toFixed(2) }),
        });
        const data = (await res.json()) as {
          valid?: boolean;
          code?: string;
          discount?: string;
          error?: string;
        };
        if (!res.ok || !data.valid) {
          throw new Error(data.error || "Cupón no válido.");
        }
        this.appliedCouponCode = data.code || rawCode;
        this.appliedCouponDiscount = Number(data.discount || 0);
        if (couponInput) couponInput.value = this.appliedCouponCode;
        if (couponStatus) {
          couponStatus.hidden = false;
          couponStatus.classList.remove("is-error");
          couponStatus.classList.add("is-valid");
          couponStatus.textContent = `Cupón ${this.appliedCouponCode} aplicado (−${money(this.appliedCouponDiscount)})`;
        }
        this.render();
      } catch (err) {
        this.appliedCouponCode = "";
        this.appliedCouponDiscount = 0;
        if (couponStatus) {
          couponStatus.hidden = false;
          couponStatus.classList.remove("is-valid");
          couponStatus.classList.add("is-error");
          couponStatus.textContent = err instanceof Error ? err.message : "No se pudo validar el cupón.";
        }
        this.render();
      } finally {
        setButtonLoading(applyCouponBtn, false);
      }
    });

    this.render();
  }

  setStep(step: "bag" | "checkout"): void {
    const bagStep = $("#cart-step-bag");
    const checkoutForm = $<HTMLFormElement>("#cart-checkout-form");
    const successBox = $("#cart-success");
    const resolvedStep = !this.cart.length ? "bag" : step;
    if (successBox) successBox.hidden = true;
    if (bagStep) bagStep.hidden = resolvedStep !== "bag";
    if (checkoutForm) checkoutForm.hidden = resolvedStep !== "checkout";
    $$<HTMLButtonElement>("[data-cart-step-tab]").forEach((tab) => {
      const active = tab.dataset.cartStepTab === resolvedStep;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
      if (tab.dataset.cartStepTab === "checkout") {
        tab.disabled = this.cart.length === 0;
      }
    });
  }

  private cartLineThumbSvg(department: string): string {
    const code = (department || "").toLowerCase();
    if (code.includes("component")) {
      return '<span class="cart-line-image-placeholder" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/></svg></span>';
    }
    if (code.includes("digital") || code.includes("gaming")) {
      return '<span class="cart-line-image-placeholder" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="3" y="7" width="18" height="10" rx="4"/><path d="M8 10v4M6 12h4"/><circle cx="15.5" cy="11" r="1"/><circle cx="17.5" cy="13" r="1"/></svg></span>';
    }
    return '<span class="cart-line-image-placeholder" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg></span>';
  }

  showCart(open = true): void {
    const panel = $("#cart-panel");
    const scrim = $(".scrim");
    if (!panel) return;

    if (open) {
      this.lastFocusedTrigger = document.activeElement as HTMLElement | null;
      this.setStep("bag");
    }

    panel.classList.toggle("is-open", open);
    scrim?.classList.toggle("is-open", open);
    panel.setAttribute("aria-hidden", String(!open));
    document.body.style.overflow = open ? "hidden" : "";

    const main = $("main");
    const header = $("header");
    const footer = $("footer");
    [main, header, footer].forEach((el) => {
      if (!el) return;
      if (open) el.setAttribute("inert", "");
      else el.removeAttribute("inert");
    });

    if (open) {
      const closeBtn = $<HTMLElement>("[data-close-cart]", panel);
      window.setTimeout(() => closeBtn?.focus(), 40);
    } else {
      this.lastFocusedTrigger?.focus();
    }
  }

  private computeAfterTierTotal(): number {
    const total = this.cart.reduce((sum, line) => sum + line.price * line.quantity, 0);
    const tierPerkNode = $<HTMLElement>("[data-tier-discount-percent]");
    const tierPercent = Number(tierPerkNode?.dataset.tierDiscountPercent || 0);
    const tierSavings = tierPercent > 0 ? Math.round(total * tierPercent) / 100 : 0;
    return Math.max(0, total - tierSavings);
  }

  render(): void {
    this.cart = this.cart.filter(
      (line) => line && this.catalog.has(Number(line.id)) && line.quantity > 0,
    );
    saveStore("sr_cart", this.cart);

    const linesNode = $("#cart-lines");
    if (linesNode) {
      linesNode.innerHTML = this.cart.length
        ? this.cart
            .map((line, index) => {
              const unitPrice = Number(line.price || 0);
              const originalPrice = Number(line.originalPrice || unitPrice);
              const image = line.image
                ? `<img src="${escapeHtml(line.image)}" alt="${escapeHtml(line.name)}" loading="lazy">`
                : this.cartLineThumbSvg(line.department || "");
              const details = Object.entries(line.data || {})
                .map(([key, value]) => `<small>${escapeHtml(key)}: ${escapeHtml(value)}</small>`)
                .join("");
              const discount =
                originalPrice > unitPrice
                  ? `<small class="cart-line-discount">Ahorras ${money((originalPrice - unitPrice) * line.quantity)}</small>`
                  : "";
              return `<li class="cart-line">
                <div class="cart-line-main">${image}<div class="cart-line-copy">
                  <b>${escapeHtml(line.name)}</b><small>${escapeHtml(line.sku || "")}</small>
                  <small>${escapeHtml(line.availability || (line.stock ? "Disponible" : "No disponible"))}</small>
                  ${details}
                  <div class="cart-line-controls">
                    <button type="button" data-quantity-index="${index}" data-change="-1" aria-label="Disminuir cantidad de ${escapeHtml(line.name)}">−</button>
                    <span>${line.quantity}</span>
                    <button type="button" data-quantity-index="${index}" data-change="1" aria-label="Aumentar cantidad de ${escapeHtml(line.name)}">+</button>
                    <button type="button" class="remove-line" data-remove-index="${index}" aria-label="Eliminar ${escapeHtml(line.name)}">Eliminar</button>
                  </div>
                </div></div>
                <div class="cart-line-pricing"><strong>${money(unitPrice * line.quantity)}</strong><small>${money(unitPrice)} c/u</small>${discount}</div>
              </li>`;
            })
            .join("")
        : '<li class="empty-state"><p>Tu bolsa está vacía.</p><button type="button" class="button button-dark" data-close-cart>Volver a la tienda</button></li>';
    }

    const count = this.cart.reduce((sum, line) => sum + line.quantity, 0);
    const total = this.cart.reduce((sum, line) => sum + line.price * line.quantity, 0);
    const countNode = $("#cart-count");
    const drawerCountNode = $("#cart-drawer-count");
    const totalNode = $("#cart-total");
    const bagTotalNode = $("#cart-bag-subtotal");
    const continueBtn = $<HTMLButtonElement>("[data-cart-continue]");
    const tierPerkNode = $<HTMLElement>("[data-tier-discount-percent]");
    const tierSavingsNode = $("#cart-tier-savings");
    const tierPercent = Number(tierPerkNode?.dataset.tierDiscountPercent || 0);
    const tierSavings = tierPercent > 0 ? Math.round(total * tierPercent) / 100 : 0;
    const netAfterTier = this.computeAfterTierTotal();
    const couponDiscount = this.appliedCouponCode ? Math.min(netAfterTier, this.appliedCouponDiscount) : 0;
    const finalTotal = Math.max(0, netAfterTier - couponDiscount);
    if (countNode) countNode.textContent = String(count);
    if (drawerCountNode) drawerCountNode.textContent = String(count);
    if (tierSavingsNode) tierSavingsNode.textContent = `−${money(tierSavings)}`;
    if (totalNode) totalNode.textContent = money(finalTotal);
    if (bagTotalNode) bagTotalNode.textContent = money(netAfterTier);
    if (continueBtn) continueBtn.disabled = this.cart.length === 0;
    const checkoutTab = $<HTMLButtonElement>('[data-cart-step-tab="checkout"]');
    if (checkoutTab) checkoutTab.disabled = this.cart.length === 0;
    if (!this.cart.length) {
      const successBox = $("#cart-success");
      if (successBox?.hidden !== false) {
        this.setStep("bag");
      }
    }
  }

  addToCart(id: number, data: Record<string, string> = {}, quantity = 1): void {
    const product = this.catalog.get(Number(id));
    if (!product || !product.stock) {
      notify("Este producto no está disponible para agregar a la bolsa.", "warning");
      return;
    }
    if (product.department === "gaming-digital") {
      void openDigitalCheckout({ product, quantity, data });
      return;
    }
    const cleanQty = Math.max(1, Math.min(99, Math.trunc(quantity) || 1));
    const key = JSON.stringify(data);
    const existing = this.cart.find(
      (line) => line.id === product.id && JSON.stringify(line.data || {}) === key,
    );
    if (existing) {
      existing.quantity = Math.min(99, existing.quantity + cleanQty);
    } else {
      this.cart.push({ ...product, quantity: cleanQty, data });
    }
    this.render();
    notify(`${product.name} se agregó a tu bolsa.`, "success");
  }

  adjustQuantity(index: number, delta: number): void {
    const line = this.cart[index];
    if (!line) return;
    if (delta > 0 && line.quantity >= 99) {
      notify("El máximo por línea es de 99 unidades.", "warning");
      return;
    }
    line.quantity += delta;
    if (line.quantity < 1) {
      this.cart.splice(index, 1);
    }
    this.render();
  }

  removeLine(index: number): void {
    if (index < 0 || index >= this.cart.length) return;
    this.cart.splice(index, 1);
    this.render();
  }

  private collectOrderFields(lines: CartLine[]): Promise<boolean> {
    const pendingFields: { line: CartLine; lineIndex: number; field: OrderFieldDef }[] = [];
    lines.forEach((line, lineIndex) => {
      const product = this.catalog.get(line.id);
      const fields: OrderFieldDef[] = product?.order_fields?.length
        ? product.order_fields
        : (product?.required || []).map((field) => ({
            key: field,
            label: field,
            type: "text",
            required: true,
            options: [],
          }));
      fields.forEach((field) => {
        if (!Object.hasOwn(line.data, field.key)) {
          pendingFields.push({ line, lineIndex, field });
        }
      });
    });

    if (!pendingFields.length) return Promise.resolve(true);

    const dialog = $<HTMLDialogElement>("#order-data-dialog");
    const form = $<HTMLFormElement>("#order-data-form");
    const container = $("#order-data-fields");
    if (!dialog || !form || !container) {
      notify("No se pudieron abrir los campos de datos del pedido.");
      return Promise.resolve(false);
    }

    container.innerHTML = pendingFields
      .map(({ line, lineIndex, field }) => {
        const name = `line-${lineIndex}-${field.key}`;
        const inputId = `order-data-${lineIndex}-${field.key}`;
        const required = field.required ? " required" : "";
        let control: string;
        if (field.type === "choice" || field.type === "boolean") {
          const options =
            field.type === "boolean"
              ? [
                  { value: "true", label: "Sí" },
                  { value: "false", label: "No" },
                ]
              : (field.options || []).map((option) => ({ value: option, label: option }));
          control = `<select id="${escapeHtml(inputId)}" name="${escapeHtml(name)}"${required}><option value="">Selecciona</option>${options
            .map(
              (option) =>
                `<option value="${escapeHtml(option.value)}">${escapeHtml(option.label)}</option>`,
            )
            .join("")}</select>`;
        } else {
          const type =
            field.type === "number"
              ? 'type="number" min="0" step="any"'
              : 'type="text" maxlength="160"';
          control = `<input id="${escapeHtml(inputId)}" name="${escapeHtml(name)}" ${type}${required}>`;
        }
        return `<label class="order-data-field" for="${escapeHtml(inputId)}"><span>${escapeHtml(field.label)}${field.required ? " · Obligatorio" : " · Opcional"}</span><small>${escapeHtml(line.name)}</small>${control}${field.help_text ? `<small>${escapeHtml(field.help_text)}</small>` : ""}</label>`;
      })
      .join("");

    return new Promise((resolve) => {
      const controller = new AbortController();
      let settled = false;
      const finish = (value: boolean) => {
        if (settled) return;
        settled = true;
        controller.abort();
        resolve(value);
      };

      dialog.addEventListener("close", () => finish(false), { signal: controller.signal });
      form.addEventListener(
        "submit",
        (event) => {
          event.preventDefault();
          const values = new FormData(form);
          pendingFields.forEach(({ line, lineIndex, field }) => {
            const value = String(values.get(`line-${lineIndex}-${field.key}`) || "").trim();
            if (value) line.data[field.key] = value;
          });
          finish(true);
          dialog.close();
        },
        { signal: controller.signal },
      );
      $$("[data-order-data-close]", dialog).forEach((button) => {
        button.addEventListener("click", () => dialog.close(), { signal: controller.signal });
      });

      dialog.showModal();
    });
  }

  async checkout(): Promise<void> {
    if (!this.cart.length) {
      notify("Agrega algún producto a tu bolsa primero.");
      return;
    }
    const pending = this.cart.map((line) => ({ ...line, data: { ...(line.data || {}) } }));
    if (!(await this.collectOrderFields(pending))) return;

    const checkoutForm = $<HTMLFormElement>("#cart-checkout-form");
    const firstNameInput = $<HTMLInputElement>("#order-first-name");
    const lastNameInput = $<HTMLInputElement>("#order-last-name");
    const cedulaInput = $<HTMLInputElement>("#order-cedula");
    const phoneInput = $<HTMLInputElement>("#order-phone");
    const emailInput = $<HTMLInputElement>("#order-email");
    const agencyInput = $<HTMLInputElement>("#order-shipping-agency");
    const noteInput = $<HTMLTextAreaElement>("#order-note");

    if (checkoutForm) clearFormErrors(checkoutForm);

    this.setStep("checkout");

    let firstInvalid: HTMLElement | null = null;
    const firstName = firstNameInput?.value.trim() || "";
    const lastName = lastNameInput?.value.trim() || "";
    const nationalId = (cedulaInput?.value.trim() || "").toUpperCase();
    const customerPhone = phoneInput?.value.trim() || "";
    const phoneDigits = customerPhone.replace(/\D/g, "");
    const customerEmail = emailInput?.value.trim() || "";
    const selectedCarrierInput = $<HTMLInputElement>('input[name="shipping_carrier"]:checked', checkoutForm || document);
    const selectedCarrier = (selectedCarrierInput?.value || "").trim().toLowerCase();
    const shippingAgency = (agencyInput?.value.trim() || "");
    const idDigits = nationalId.replace(/\D/g, "");

    if (firstName.length < 2) {
      setFieldError(firstNameInput, "order-first-name-error", "Escribe tu nombre (mínimo 2 caracteres).");
      firstInvalid = firstInvalid || firstNameInput;
    }
    if (lastName.length < 2) {
      setFieldError(lastNameInput, "order-last-name-error", "Escribe tu apellido (mínimo 2 caracteres).");
      firstInvalid = firstInvalid || lastNameInput;
    }
    if (idDigits.length < 6 || !/^[VEJPG]?-?[\d.\s]{5,18}$/i.test(nationalId)) {
      setFieldError(cedulaInput, "order-cedula-error", "Ingresa una cédula válida (ejemplo: V-25123456).");
      firstInvalid = firstInvalid || cedulaInput;
    }
    if (phoneDigits.length < 6) {
      setFieldError(phoneInput, "order-phone-error", "Ingresa un teléfono válido con al menos 6 dígitos.");
      firstInvalid = firstInvalid || phoneInput;
    }
    if (!customerEmail || (emailInput && !emailInput.checkValidity())) {
      setFieldError(emailInput, "order-email-error", "Ingresa un correo electrónico válido.");
      firstInvalid = firstInvalid || emailInput;
    }
    if ((selectedCarrier !== "zoom" && selectedCarrier !== "mrw") || shippingAgency.length < 5) {
      setFieldError(
        agencyInput,
        "order-shipping-agency-error",
        "Elige ZOOM o MRW e indica la dirección de tu agencia (mínimo 5 caracteres).",
      );
      firstInvalid = firstInvalid || agencyInput;
    }

    if (firstInvalid) {
      firstInvalid.focus();
      return;
    }

    const fullName = `${firstName} ${lastName}`.trim();

    this.cart = pending;
    this.render();

    const button = $<HTMLButtonElement>("#checkout");
    setButtonLoading(button, true, "Registrando pedido…");

    let clientToken = sessionStorage.getItem("sr_checkout_token");
    if (!clientToken) {
      clientToken =
        window.crypto?.randomUUID?.() ||
        "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (char) => {
          const value = (Math.random() * 16) | 0;
          return (char === "x" ? value : (value & 3) | 8).toString(16);
        });
      sessionStorage.setItem("sr_checkout_token", clientToken);
    }

    try {
      const response = await fetch("/api/pedido/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken(),
        },
        body: JSON.stringify({
          client_token: clientToken,
          checkout_version: 2,
          customer: fullName,
          customer_first_name: firstName,
          customer_last_name: lastName,
          national_id: nationalId,
          contact_phone: customerPhone,
          contact_email: customerEmail,
          shipping_carrier: selectedCarrier,
          shipping_agency: shippingAgency,
          coupon_code: this.appliedCouponCode,
          notes: noteInput?.value || "",
          items: pending.map((line) => ({
            id: line.id,
            quantity: line.quantity,
            data: line.data,
          })),
        }),
      });
      const result = (await response.json()) as {
        error?: string;
        whatsapp_url?: string;
        reference?: string;
      };
      if (!response.ok) {
        throw new Error(result.error || "No se pudo registrar la solicitud.");
      }
      if (!result.whatsapp_url) {
        throw new Error("Se registró el pedido, pero falta preparar el enlace de WhatsApp.");
      }
      this.cart = [];
      this.appliedCouponCode = "";
      this.appliedCouponDiscount = 0;
      const couponStatusEl = $("#order-coupon-status");
      if (couponStatusEl) couponStatusEl.hidden = true;
      sessionStorage.removeItem("sr_checkout_token");
      this.render();
      if (checkoutForm) {
        checkoutForm.reset();
        $$<HTMLInputElement>("input[data-default-value]", checkoutForm).forEach((el) => {
          el.value = el.dataset.defaultValue || "";
        });
        $$<HTMLInputElement>("input[data-default-checked]", checkoutForm).forEach((el) => {
          el.checked = el.dataset.defaultChecked === "true";
        });
      }

      const successBox = $("#cart-success");
      const refNode = $("#cart-success-ref");
      const waLink = $<HTMLAnchorElement>("#cart-success-wa");
      if (refNode) refNode.textContent = result.reference || "";
      if (waLink) waLink.href = result.whatsapp_url;
      if (checkoutForm && successBox) {
        const bagStep = $("#cart-step-bag");
        if (bagStep) bagStep.hidden = true;
        checkoutForm.hidden = true;
        successBox.hidden = false;
        waLink?.focus();
      }

      window.open(result.whatsapp_url, "_blank", "noopener,noreferrer");
      notify(`Pedido ${result.reference} registrado; falta confirmarlo.`, "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Error de conexión.", "error");
    } finally {
      setButtonLoading(button, false);
    }
  }
}
