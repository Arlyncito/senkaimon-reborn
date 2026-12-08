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
