import { $ } from "./dom";
import { attachDialogBackdropClose } from "./dialog";

export function confirmAction(message: string): Promise<boolean> {
  const dialog = $<HTMLDialogElement>("#confirm-dialog");
  const messageNode = $("#confirm-dialog-message");
  const acceptButton = $<HTMLButtonElement>("[data-confirm-accept]", dialog || undefined);
  const cancelButtons = dialog
    ? [...dialog.querySelectorAll<HTMLButtonElement>("[data-confirm-cancel]")]
    : [];

  if (!dialog || !messageNode || !acceptButton) {
    return Promise.resolve(false);
  }

  attachDialogBackdropClose(dialog);
  messageNode.textContent = message;

  return new Promise((resolve) => {
    const controller = new AbortController();
    let settled = false;
    const finish = (accepted: boolean) => {
      if (settled) return;
      settled = true;
      controller.abort();
      resolve(accepted);
    };

    dialog.addEventListener("close", () => finish(false), { signal: controller.signal });
    acceptButton.addEventListener(
      "click",
      () => {
        finish(true);
        dialog.close();
      },
      { signal: controller.signal },
    );
    cancelButtons.forEach((button) => {
      button.addEventListener("click", () => dialog.close(), { signal: controller.signal });
    });

    dialog.showModal();
  });
}
