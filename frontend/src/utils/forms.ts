export type ValidatableControl = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

export function setFieldError(
  field: ValidatableControl | null,
  errorId: string,
  message: string,
): void {
  const errorEl = document.getElementById(errorId);
  if (errorEl) errorEl.textContent = message;
  if (!field) return;
  if (message) field.setAttribute("aria-invalid", "true");
  else field.removeAttribute("aria-invalid");
}

export function clearFormErrors(root: ParentNode): void {
  root.querySelectorAll<HTMLElement>(".field-error").forEach((el) => {
    el.textContent = "";
  });
  root.querySelectorAll<HTMLElement>("[aria-invalid]").forEach((el) => {
    el.removeAttribute("aria-invalid");
  });
}

export function setButtonLoading(
  button: HTMLButtonElement | null,
  loading: boolean,
  loadingLabel = "Procesando…",
): void {
  if (!button) return;
  if (loading) {
    if (!button.dataset.originalLabel) {
      button.dataset.originalLabel = button.textContent || "";
    }
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    button.textContent = loadingLabel;
  } else {
    button.disabled = false;
    button.removeAttribute("aria-busy");
    if (button.dataset.originalLabel) {
      button.textContent = button.dataset.originalLabel;
    }
  }
}

export async function copyToClipboard(url: string, successMessage: string, notify: (text: string) => void): Promise<void> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(url);
      notify(successMessage);
      return;
    }
  } catch {
    // Fallback below
  }
  const input = document.createElement("input");
  input.value = url;
  input.setAttribute("readonly", "");
  input.className = "sr-only";
  document.body.appendChild(input);
  input.select();
  try {
    document.execCommand("copy");
    notify(successMessage);
  } catch {
    notify(`Enlace listo: ${url}`);
  } finally {
    input.remove();
  }
}
