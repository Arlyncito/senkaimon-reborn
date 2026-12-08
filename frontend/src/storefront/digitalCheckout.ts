import { $, $$, csrfToken, escapeHtml, money, notify } from "../utils/dom";
import { attachDialogBackdropClose } from "../utils/dialog";
import { clearFormErrors, setButtonLoading, setFieldError } from "../utils/forms";
import { StudioSwal } from "../utils/confirm";
import type { OrderFieldDef, StoreProduct } from "./cart";

export interface DigitalCheckoutRequest {
  product: StoreProduct;
  quantity: number;
  data?: Record<string, string>;
  playerUserId?: string;
  playerZoneId?: string;
  playerNickname?: string;
}

let activeDigitalRequest: DigitalCheckoutRequest | null = null;
let dialogInitialized = false;

export async function promptGuestBenefitsBeforeCheckout(): Promise<boolean> {
  if (document.body.dataset.authenticated === "true") return true;
  const loginUrl = document.body.dataset.loginUrl || "/cuenta/ingresar/";
  const registerUrl = document.body.dataset.registerUrl || "/cuenta/registro/";
  const nextParam = `?next=${encodeURIComponent(location.pathname + location.search)}`;

  const result = await StudioSwal.fire({
    title: "¡Regístrate y gana recompensas!",
    html:
      '<p>Si creas tu cuenta o inicias sesión antes de confirmar tu pedido obtienes:</p>' +
      '<ul class="sr-swal-benefits">' +
      "<li><b>Senkai Points</b> acumulables en cada compra</li>" +
      "<li><b>Cupones de descuento en USD</b> y niveles de beneficio</li>" +
      "<li><b>Historial de órdenes</b>, IDs guardados y seguimiento directo</li>" +
      "</ul>",
    icon: "info",
    showCancelButton: true,
    showDenyButton: true,
    confirmButtonText: "Registrarme / Iniciar sesión",
    denyButtonText: "Continuar como invitado",
    cancelButtonText: "Volver",
    reverseButtons: false,
    focusConfirm: true,
    customClass: {
      container: "sr-swal-container",
      popup: "sr-swal-popup",
      title: "sr-swal-title",
      htmlContainer: "sr-swal-body",
      actions: "sr-swal-actions",
      confirmButton: "button button-green sr-swal-confirm",
      denyButton: "button button-dark sr-swal-deny",
      cancelButton: "button button-quiet sr-swal-cancel",
    },
  });

  if (result.isConfirmed) {
    const goLogin = await StudioSwal.fire({
      title: "¿Ya tienes cuenta?",
      text: "Elige si deseas crear una cuenta nueva o iniciar sesión.",
      icon: "question",
      showCancelButton: true,
      showDenyButton: true,
      confirmButtonText: "Crear cuenta",
      denyButtonText: "Iniciar sesión",
      cancelButtonText: "Cancelar",
      reverseButtons: false,
    });
    if (goLogin.isConfirmed) {
      location.assign(`${registerUrl}${nextParam}`);
    } else if (goLogin.isDenied) {
      location.assign(`${loginUrl}${nextParam}`);
    }
    return false;
  }

  return Boolean(result.isDenied);
}

export function initDigitalCheckout(): void {
  if (dialogInitialized) return;
  const dialog = $<HTMLDialogElement>("#digital-checkout-dialog");
  const form = $<HTMLFormElement>("#digital-checkout-form");
  const successBox = $("#digital-success");
  if (!dialog || !form) return;
  dialogInitialized = true;

  attachDialogBackdropClose(dialog);

  $$<HTMLElement>("[data-digital-close]", dialog).forEach((btn) => {
    btn.addEventListener("click", () => dialog.close());
  });

  [
    ["#digital-customer-name", "digital-name-error"],
    ["#digital-customer-phone", "digital-phone-error"],
    ["#digital-customer-email", "digital-email-error"],
  ].forEach(([selector, errorId]) => {
    $<HTMLInputElement>(selector, form)?.addEventListener("input", (event) => {
      setFieldError(event.currentTarget as HTMLInputElement, errorId, "");
    });
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!activeDigitalRequest) return;

    clearFormErrors(form);
    const nameInput = $<HTMLInputElement>("#digital-customer-name", form);
    const phoneInput = $<HTMLInputElement>("#digital-customer-phone", form);
    const emailInput = $<HTMLInputElement>("#digital-customer-email", form);
    const couponInput = $<HTMLInputElement>("#digital-coupon-input", form);
    const noteInput = $<HTMLInputElement>("#digital-customer-note", form);
    const submitBtn = $<HTMLButtonElement>("#digital-checkout-submit", form);

    const customer = nameInput?.value.trim() || "";
    const contactPhone = phoneInput?.value.trim() || "";
    const phoneDigits = contactPhone.replace(/\D/g, "");
    const contactEmail = emailInput?.value.trim() || "";

    let firstInvalid: HTMLElement | null = null;
    if (customer.length < 2) {
      setFieldError(nameInput, "digital-name-error", "Escribe tu nombre (mínimo 2 caracteres).");
      firstInvalid = firstInvalid || nameInput;
    }
    if (phoneDigits.length < 6) {
      setFieldError(phoneInput, "digital-phone-error", "Ingresa un WhatsApp válido (mínimo 6 dígitos).");
      firstInvalid = firstInvalid || phoneInput;
    }
    if (contactEmail && emailInput && !emailInput.checkValidity()) {
      setFieldError(emailInput, "digital-email-error", "Ingresa un correo electrónico válido.");
      firstInvalid = firstInvalid || emailInput;
    }

    const extraData: Record<string, string> = { ...(activeDigitalRequest.data || {}) };
    const fieldsContainer = $("#digital-order-fields", form);
    if (fieldsContainer) {
      $$<HTMLInputElement | HTMLSelectElement>("input, select", fieldsContainer).forEach((el) => {
        const key = el.dataset.digitalFieldKey || el.name;
        const val = el.value.trim();
        if (el.required && !val && !firstInvalid) {
          firstInvalid = el;
          notify("Completa los datos requeridos del servicio digital.", "warning");
        }
        if (key && val) extraData[key] = val;
      });
    }

    if (firstInvalid) {
      firstInvalid.focus();
      return;
    }

    setButtonLoading(submitBtn, true, "Procesando orden digital…");
    const token =
      window.crypto?.randomUUID?.() ||
      "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
        const r = (Math.random() * 16) | 0;
        return (c === "x" ? r : (r & 3) | 8).toString(16);
      });

    try {
      const response = await fetch(
        dialog.dataset.digitalOrderUrl || "/api/recargas/pedido/",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken(),
          },
          body: JSON.stringify({
            client_token: token,
            customer,
            contact_phone: contactPhone,
            contact_email: contactEmail,
            coupon_code: couponInput?.value.trim().toUpperCase() || "",
            notes: noteInput?.value.trim() || "",
            player_user_id: activeDigitalRequest.playerUserId || "",
            player_zone_id: activeDigitalRequest.playerZoneId || "",
            player_nickname: activeDigitalRequest.playerNickname || "",
            items: [
              {
                id: activeDigitalRequest.product.id,
                quantity: activeDigitalRequest.quantity,
                data: extraData,
              },
            ],
          }),
        },
      );
      const result = (await response.json()) as {
        error?: string;
        reference?: string;
        whatsapp_url?: string;
      };
      if (!response.ok) {
        throw new Error(result.error || "No se pudo registrar la orden digital.");
      }

      if (successBox) {
        form.hidden = true;
        successBox.hidden = false;
        const refEl = $("#digital-success-ref", successBox);
        const waEl = $<HTMLAnchorElement>("#digital-success-wa", successBox);
        if (refEl) refEl.textContent = result.reference || "";
        if (waEl && result.whatsapp_url) {
          waEl.href = result.whatsapp_url;
          waEl.focus();
        }
      }
      if (result.whatsapp_url) {
        window.open(result.whatsapp_url, "_blank", "noopener,noreferrer");
      }
      notify(`Orden digital ${result.reference} registrada.`, "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Error de conexión.", "error");
    } finally {
      setButtonLoading(submitBtn, false);
    }
  });
}

export async function openDigitalCheckout(req: DigitalCheckoutRequest): Promise<void> {
  initDigitalCheckout();
  const dialog = $<HTMLDialogElement>("#digital-checkout-dialog");
  const form = $<HTMLFormElement>("#digital-checkout-form");
  const successBox = $("#digital-success");
  if (!dialog || !form) {
    notify("No se pudo abrir el formulario de compra digital.", "error");
    return;
  }

  const proceed = await promptGuestBenefitsBeforeCheckout();
  if (!proceed) return;

  activeDigitalRequest = req;
  form.hidden = false;
  if (successBox) successBox.hidden = true;
  clearFormErrors(form);

  // Restore defaults from authenticated profile
  $$<HTMLInputElement>("input[data-default-value]", form).forEach((input) => {
    input.value = input.dataset.defaultValue || "";
  });
  const noteInput = $<HTMLInputElement>("#digital-customer-note", form);
  if (noteInput) noteInput.value = "";
  const couponInput = $<HTMLInputElement>("#digital-coupon-input", form);
  if (couponInput) couponInput.value = "";

  const nameEl = $("#digital-summary-name", dialog);
  const metaEl = $("#digital-summary-meta", dialog);
  const totalEl = $("#digital-summary-total", dialog);
  if (nameEl) nameEl.textContent = `${req.product.name} × ${req.quantity}`;
  if (metaEl) {
    const playerMeta = req.playerNickname
      ? `${req.playerNickname} (${req.playerUserId || ""}${req.playerZoneId ? ` · ${req.playerZoneId}` : ""})`
      : req.product.category || "Entrega digital";
    metaEl.textContent = playerMeta;
  }
  if (totalEl) totalEl.textContent = money(req.product.price * req.quantity);

  const fieldsContainer = $("#digital-order-fields", form);
  if (fieldsContainer) {
    const existingData = req.data || {};
    const defs: OrderFieldDef[] = req.product.order_fields?.length
      ? req.product.order_fields
      : (req.product.required || []).map((field) => ({
          key: field,
          label: field,
          type: "text",
          required: true,
          options: [],
        }));
    const pending = defs.filter((def) => !Object.hasOwn(existingData, def.key));
    fieldsContainer.innerHTML = pending
      .map((field) => {
        const inputId = `digital-field-${escapeHtml(field.key)}`;
        const required = field.required ? " required" : "";
        let control = "";
        if (field.type === "choice" || field.type === "boolean") {
          const opts =
            field.type === "boolean"
              ? [
                  { value: "true", label: "Sí" },
                  { value: "false", label: "No" },
                ]
              : (field.options || []).map((opt) => ({ value: opt, label: opt }));
          control = `<select id="${inputId}" data-digital-field-key="${escapeHtml(field.key)}"${required}><option value="">Selecciona</option>${opts
            .map((o) => `<option value="${escapeHtml(o.value)}">${escapeHtml(o.label)}</option>`)
            .join("")}</select>`;
        } else {
          const type = field.type === "number" ? 'type="number" min="0" step="any"' : 'type="text" maxlength="160"';
          control = `<input id="${inputId}" data-digital-field-key="${escapeHtml(field.key)}" ${type}${required}>`;
        }
        return `<label class="order-data-field" for="${inputId}"><span>${escapeHtml(field.label)}${field.required ? " *" : ""}</span>${control}</label>`;
      })
      .join("");
  }

  dialog.showModal();
}
