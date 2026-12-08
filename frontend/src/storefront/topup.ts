import { $, $$, csrfToken, money, notify } from "../utils/dom";
import { setButtonLoading } from "../utils/forms";
import { openDigitalCheckout } from "./digitalCheckout";
import type { StoreProduct } from "./cart";

interface ValidateIdResponse {
  valid: boolean;
  nickname?: string;
  region?: string;
  provider?: string;
  error?: string;
}

export function initDirectTopUp(): void {
  const studio = $<HTMLElement>("#topup-studio");
  if (!studio) return;

  const gameSlug = studio.dataset.gameSlug || "";
  const validateUrl = studio.dataset.validateUrl || "/api/recargas/validar-id/";
  const requiresZone = studio.dataset.requiresZone === "true";
  const requiresServer = studio.dataset.requiresServer === "true";
  const userLabel = studio.dataset.userLabel || "Player ID";
  const zoneLabel = studio.dataset.zoneLabel || "Zone ID";

  const userInput = $<HTMLInputElement>("#topup-user-id", studio);
  const zoneInput = $<HTMLInputElement>("#topup-zone-id", studio);
  const serverSelect = $<HTMLSelectElement>("#topup-server", studio);
  const verifyBtn = $<HTMLButtonElement>("#topup-verify-btn", studio);
  const verifyBox = $<HTMLElement>("#topup-verify-result", studio);

  const packageButtons = $$<HTMLButtonElement>("[data-topup-package]", studio);
  const summaryPackageEl = $("#topup-summary-package", studio);
  const summaryPlayerEl = $("#topup-summary-player", studio);
  const summaryTotalEl = $("#topup-summary-total", studio);
  const qtyValueEl = $("#topup-qty-value", studio);
  const qtyDecBtn = $<HTMLButtonElement>("#topup-qty-dec", studio);
  const qtyIncBtn = $<HTMLButtonElement>("#topup-qty-inc", studio);
  const addCartBtn = $<HTMLButtonElement>("#topup-add-cart", studio);

  let selectedPackageId = 0;
  let selectedPackageName = "";
  let selectedPackagePrice = 0;
  let quantity = 1;
  let verifiedNickname = "";
  let verifiedRegion = "";

  const getPlayerPayload = () => {
    const userId = userInput?.value.trim() || "";
    const zoneOrServer = requiresServer
      ? serverSelect?.value.trim() || ""
      : requiresZone
        ? zoneInput?.value.trim() || ""
        : "";
    return {
      user_id: userId,
      zone_id: requiresZone ? zoneOrServer : "",
      server: requiresServer ? zoneOrServer : "",
      zone_or_server: zoneOrServer,
    };
  };

  const renderSummary = () => {
    if (qtyValueEl) qtyValueEl.textContent = String(quantity);
    if (summaryPackageEl) {
      summaryPackageEl.textContent = selectedPackageId
        ? `${selectedPackageName} × ${quantity}`
        : "Selecciona un paquete en el Paso 2";
    }
    if (summaryPlayerEl) {
      const { user_id, zone_or_server } = getPlayerPayload();
      if (verifiedNickname) {
        summaryPlayerEl.textContent = `${verifiedNickname} (${user_id}${zone_or_server ? ` · ${zone_or_server}` : ""})`;
        summaryPlayerEl.classList.add("is-verified");
      } else if (user_id) {
        summaryPlayerEl.textContent = `ID ${user_id} (sin verificar)`;
        summaryPlayerEl.classList.remove("is-verified");
      } else {
        summaryPlayerEl.textContent = "Ingresa y verifica tu ID";
        summaryPlayerEl.classList.remove("is-verified");
      }
    }
    if (summaryTotalEl) {
      summaryTotalEl.textContent = money(selectedPackagePrice * quantity);
    }
    if (addCartBtn) {
      addCartBtn.disabled = !selectedPackageId;
    }
  };

  const clearVerification = () => {
    verifiedNickname = "";
    verifiedRegion = "";
    if (verifyBox) {
      verifyBox.hidden = true;
      verifyBox.classList.remove("is-valid", "is-error");
      verifyBox.textContent = "";
    }
    renderSummary();
  };

  [userInput, zoneInput].forEach((input) => {
    input?.addEventListener("input", clearVerification);
  });
  serverSelect?.addEventListener("change", clearVerification);

  const verifyPlayerId = async (): Promise<boolean> => {
    const { user_id, zone_id, server, zone_or_server } = getPlayerPayload();
    if (!user_id) {
      if (verifyBox) {
        verifyBox.hidden = false;
        verifyBox.classList.remove("is-valid");
        verifyBox.classList.add("is-error");
        verifyBox.textContent = `Ingresa tu ${userLabel} antes de verificar.`;
      }
      userInput?.focus();
      notify(`Ingresa tu ${userLabel}.`, "warning");
      return false;
    }
    if ((requiresZone || requiresServer) && !zone_or_server) {
      if (verifyBox) {
        verifyBox.hidden = false;
        verifyBox.classList.remove("is-valid");
        verifyBox.classList.add("is-error");
        verifyBox.textContent = `Completa ${zoneLabel} para continuar.`;
      }
      (requiresServer ? serverSelect : zoneInput)?.focus();
      notify(`Completa ${zoneLabel}.`, "warning");
      return false;
    }

    setButtonLoading(verifyBtn, true, "Verificando…");
    try {
      const response = await fetch(validateUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken(),
        },
        body: JSON.stringify({
          game_slug: gameSlug,
          user_id,
          zone_id,
          server,
        }),
      });
      const result = (await response.json()) as ValidateIdResponse;
      if (!response.ok || !result.valid) {
        throw new Error(result.error || "No pudimos verificar ese ID.");
      }
      verifiedNickname = result.nickname || "";
      verifiedRegion = result.region || "";
      if (verifyBox) {
        verifyBox.hidden = false;
        verifyBox.classList.remove("is-error");
        verifyBox.classList.add("is-valid");
        verifyBox.textContent = `Jugador verificado: ${verifiedNickname}${verifiedRegion ? ` · ${verifiedRegion}` : ""}`;
      }
      renderSummary();
      notify(`ID verificado: ${verifiedNickname}`, "success");
      return true;
    } catch (error) {
      verifiedNickname = "";
      verifiedRegion = "";
      const message = error instanceof Error ? error.message : "Error de verificación.";
      if (verifyBox) {
        verifyBox.hidden = false;
        verifyBox.classList.remove("is-valid");
        verifyBox.classList.add("is-error");
        verifyBox.textContent = message;
      }
      renderSummary();
      notify(message, "error");
      return false;
    } finally {
      setButtonLoading(verifyBtn, false);
    }
  };

  verifyBtn?.addEventListener("click", () => {
    void verifyPlayerId();
  });

  // Saved game account pills (1-click autofill + instant verify)
  const savedPills = $$<HTMLButtonElement>(".topup-saved-pill", studio);
  savedPills.forEach((pill) => {
    pill.addEventListener("click", () => {
      savedPills.forEach((btn) => btn.classList.remove("is-selected"));
      pill.classList.add("is-selected");
      const uid = pill.dataset.savedUid || "";
      const zone = pill.dataset.savedZone || "";
      if (userInput) userInput.value = uid;
      if (requiresServer && serverSelect && zone) {
        serverSelect.value = zone;
      } else if (requiresZone && zoneInput) {
        zoneInput.value = zone;
      }
      clearVerification();
      void verifyPlayerId();
    });
  });

  packageButtons.forEach((button) => {
    button.addEventListener("click", () => {
      packageButtons.forEach((btn) => {
        btn.classList.remove("is-selected");
        btn.setAttribute("aria-pressed", "false");
      });
      button.classList.add("is-selected");
      button.setAttribute("aria-pressed", "true");
      selectedPackageId = Number(button.dataset.topupPackage || 0);
      selectedPackageName = button.dataset.packageName || "";
      selectedPackagePrice = Number((button.dataset.packagePrice || "0").replace(",", ".")) || 0;
      renderSummary();
    });
  });

  qtyDecBtn?.addEventListener("click", () => {
    if (quantity > 1) {
      quantity -= 1;
      renderSummary();
    }
  });
  qtyIncBtn?.addEventListener("click", () => {
    if (quantity < 20) {
      quantity += 1;
      renderSummary();
    }
  });

  addCartBtn?.addEventListener("click", async () => {
    if (!selectedPackageId) {
      notify("Elige un paquete de recarga en el Paso 2.", "warning");
      return;
    }
    if (!verifiedNickname) {
      const ok = await verifyPlayerId();
      if (!ok) return;
    }
    const { user_id, zone_or_server } = getPlayerPayload();
    const orderData: Record<string, string> = {
      player_user_id: user_id,
      player_nickname: verifiedNickname,
    };
    if (requiresZone || requiresServer) {
      orderData.player_zone_id = zone_or_server;
    }
    const syntheticProduct: StoreProduct = {
      id: selectedPackageId,
      name: `${studio.dataset.gameName || "Recarga"} · ${selectedPackageName}`.trim(),
      sku: "",
      price: selectedPackagePrice,
      originalPrice: selectedPackagePrice,
      stock: true,
      department: "gaming-digital",
      category: studio.dataset.gameName || "Recarga directa",
      category_id: 0,
      required: [],
    };
    await openDigitalCheckout({
      product: syntheticProduct,
      quantity,
      data: orderData,
      playerUserId: user_id,
      playerZoneId: requiresZone || requiresServer ? zone_or_server : "",
      playerNickname: verifiedNickname,
    });
  });

  // Auto-select prefilled package (Repeat flow) or first available package
  const prefillPkg = Number(studio.dataset.prefillPkg || 0);
  const matchingPkg = prefillPkg
    ? packageButtons.find((btn) => !btn.disabled && Number(btn.dataset.topupPackage) === prefillPkg)
    : undefined;
  const initialPkg = matchingPkg || packageButtons.find((btn) => !btn.disabled);
  if (initialPkg) {
    initialPkg.click();
  } else {
    renderSummary();
  }
  if (userInput?.value.trim()) {
    const hasRequiredZone = (!requiresZone && !requiresServer) || Boolean(getPlayerPayload().zone_or_server);
    if (hasRequiredZone) {
      void verifyPlayerId();
    }
  }
}
