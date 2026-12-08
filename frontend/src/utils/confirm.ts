import Swal, { type SweetAlertIcon } from "sweetalert2";

export interface ConfirmOptions {
  title?: string;
  confirmText?: string;
  cancelText?: string;
  icon?: SweetAlertIcon;
  danger?: boolean;
}

export const StudioSwal = Swal.mixin({
  buttonsStyling: false,
  reverseButtons: true,
  focusCancel: true,
  customClass: {
    container: "sr-swal-container",
    popup: "sr-swal-popup",
    title: "sr-swal-title",
    htmlContainer: "sr-swal-body",
    actions: "sr-swal-actions",
    confirmButton: "button button-green sr-swal-confirm",
    cancelButton: "button button-quiet sr-swal-cancel",
    denyButton: "button button-dark sr-swal-deny",
  },
});

export async function confirmAction(
  message: string,
  options: ConfirmOptions = {},
): Promise<boolean> {
  const {
    title = "Confirmar acción",
    confirmText = "Confirmar",
    cancelText = "Cancelar",
    icon = options.danger ? "warning" : "question",
    danger = false,
  } = options;

  const result = await StudioSwal.fire({
    title,
    text: message,
    icon,
    showCancelButton: true,
    confirmButtonText: confirmText,
    cancelButtonText: cancelText,
    customClass: {
      container: "sr-swal-container",
      popup: "sr-swal-popup",
      title: "sr-swal-title",
      htmlContainer: "sr-swal-body",
      actions: "sr-swal-actions",
      confirmButton: danger ? "button button-danger sr-swal-confirm" : "button button-green sr-swal-confirm",
      cancelButton: "button button-quiet sr-swal-cancel",
    },
  });
  return Boolean(result.isConfirmed);
}

const AdminToastSwal = Swal.mixin({
  toast: true,
  position: "top-end",
  showConfirmButton: false,
  showCloseButton: true,
  timer: 4200,
  timerProgressBar: true,
  buttonsStyling: false,
  customClass: {
    popup: "sr-swal-toast",
    title: "sr-swal-toast-title",
    closeButton: "sr-swal-toast-close",
  },
});

export function showAdminToast(
  message: string,
  icon: SweetAlertIcon = "info",
): void {
  if (!message) return;
  void AdminToastSwal.fire({
    icon,
    title: message,
  });
}

export async function promptReasonAction(options: {
  title: string;
  text?: string;
  placeholder?: string;
  confirmText?: string;
  danger?: boolean;
  required?: boolean;
}): Promise<string | null> {
  const {
    title,
    text = "",
    placeholder = "Escribe el motivo o nota de moderación...",
    confirmText = "Guardar",
    danger = false,
    required = false,
  } = options;

  const result = await StudioSwal.fire({
    title,
    text,
    icon: danger ? "warning" : "question",
    input: "textarea",
    inputPlaceholder: placeholder,
    inputAttributes: {
      maxlength: "400",
      "aria-label": placeholder,
    },
    showCancelButton: true,
    confirmButtonText: confirmText,
    cancelButtonText: "Cancelar",
    customClass: {
      container: "sr-swal-container",
      popup: "sr-swal-popup",
      title: "sr-swal-title",
      htmlContainer: "sr-swal-body",
      input: "sr-swal-textarea",
      actions: "sr-swal-actions",
      confirmButton: danger
        ? "button button-danger sr-swal-confirm"
        : "button button-green sr-swal-confirm",
      cancelButton: "button button-quiet sr-swal-cancel",
    },
    inputValidator: (value) => {
      if (required && !String(value || "").trim()) {
        return "Indica un motivo para continuar.";
      }
      return undefined;
    },
  });

  if (!result.isConfirmed) return null;
  return String(result.value ?? "").trim();
}
