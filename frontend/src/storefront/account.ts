import { $, $$, notify } from "../utils/dom";
import { attachDialogBackdropClose, handleFocusTrap } from "../utils/dialog";
import { copyToClipboard } from "../utils/forms";

interface SavedGameMeta {
  id: number;
  name: string;
  user_label: string;
  zone_label: string;
  requires_zone: boolean;
  requires_server: boolean;
  servers: string[];
}

export function initAccountExperience(): void {
  const drawer = $<HTMLElement>("#account-drawer");
  const trigger = $<HTMLElement>("[data-account-drawer-trigger]");
  const scrim = $<HTMLElement>(".account-drawer-scrim");
  let lastTrigger: HTMLElement | null = null;

  const setDrawerOpen = (open: boolean): void => {
    if (!drawer) return;
    if (open) {
      lastTrigger = (document.activeElement as HTMLElement | null) || trigger;
    }
    drawer.classList.toggle("is-open", open);
    scrim?.classList.toggle("is-open", open);
    drawer.setAttribute("aria-hidden", String(!open));
    trigger?.setAttribute("aria-expanded", String(open));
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
      const closeBtn = $<HTMLElement>("[data-close-account-drawer]", drawer);
      window.setTimeout(() => closeBtn?.focus(), 40);
    } else {
      lastTrigger?.focus();
    }
  };

  trigger?.addEventListener("click", () => {
    const isOpen = drawer?.classList.contains("is-open") ?? false;
    setDrawerOpen(!isOpen);
  });

  $$<HTMLElement>("[data-close-account-drawer]").forEach((btn) => {
    btn.addEventListener("click", () => setDrawerOpen(false));
  });

  drawer?.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      setDrawerOpen(false);
      return;
    }
    handleFocusTrap(drawer, event);
  });

  // Creator code modal
  const creatorDialog = $<HTMLDialogElement>("#creator-code-dialog");
  attachDialogBackdropClose(creatorDialog);
  $$<HTMLElement>("[data-open-creator-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      creatorDialog?.showModal();
      $<HTMLInputElement>("input[name='code']", creatorDialog ?? document)?.focus();
    });
  });
  $$<HTMLElement>("[data-close-creator-modal]").forEach((btn) => {
    btn.addEventListener("click", () => creatorDialog?.close());
  });

  // Coupon code clipboard buttons
  document.addEventListener("click", (event) => {
    const btn = (event.target as Element).closest<HTMLElement>("[data-copy-code]");
    if (!btn) return;
    const code = btn.dataset.copyCode || "";
    if (!code) return;
    void copyToClipboard(code, `Cupón ${code} copiado al portapapeles.`, (msg) =>
      notify(msg, "success"),
    );
  });

  // Saved game account form dynamic labels / requirements
  const gamesMetaNode = $("#saved-games-meta");
  const gameSelect = $<HTMLSelectElement>("#id_game");
  if (gamesMetaNode && gameSelect) {
    try {
      const metas = JSON.parse(gamesMetaNode.textContent || "[]") as SavedGameMeta[];
      const metaById = new Map<number, SavedGameMeta>(metas.map((item) => [item.id, item]));
      const uidLabel = $("#saved-uid-label");
      const zoneField = $("#saved-zone-field");
      const zoneLabel = $("#saved-zone-label");
      const zoneHint = $("#saved-zone-hint");
      const zoneInput = $<HTMLInputElement>("#id_player_zone_id");

      const syncFieldsForGame = (): void => {
        const meta = metaById.get(Number(gameSelect.value));
        if (!meta) return;
        if (uidLabel) uidLabel.textContent = meta.user_label;
        const needsZone = meta.requires_zone || meta.requires_server;
        if (zoneField) zoneField.hidden = !needsZone;
        if (zoneLabel) zoneLabel.textContent = meta.zone_label;
        if (zoneInput) {
          zoneInput.required = needsZone;
          zoneInput.placeholder = meta.requires_server
            ? `Ej. ${meta.servers.slice(0, 3).join(", ")}`
            : meta.requires_zone
              ? "Ej. 1723"
              : "No requerido";
        }
        if (zoneHint) {
          zoneHint.textContent = meta.requires_server && meta.servers.length
            ? `Servidores disponibles: ${meta.servers.join(", ")}`
            : meta.requires_zone
              ? `Requerido para ${meta.name}.`
              : "Este juego no requiere servidor adicional.";
        }
      };

      gameSelect.addEventListener("change", syncFieldsForGame);
      syncFieldsForGame();
    } catch {
      // Ignore malformed metadata gracefully
    }
  }
}
