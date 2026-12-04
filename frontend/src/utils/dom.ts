export const $ = <T extends Element = HTMLElement>(
  selector: string,
  root: Document | Element = document,
): T | null => root.querySelector<T>(selector);

export const $$ = <T extends Element = HTMLElement>(
  selector: string,
  root: Document | Element = document,
): T[] => [...root.querySelectorAll<T>(selector)];

export function escapeHtml(value: unknown): string {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[char] ?? char);
}

export function money(amount: number | string | null | undefined): string {
  return `$${Number(amount || 0).toFixed(2)}`;
}

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

export type NotifyLevel = "info" | "success" | "warning" | "error";

let toastTimer: number | undefined;

const TOAST_ICONS: Record<NotifyLevel, string> = {
  success:
    '<svg class="sr-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
  warning:
    '<svg class="sr-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>',
  error:
    '<svg class="sr-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/></svg>',
  info:
    '<svg class="sr-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg>',
};

export function notify(text: string, level: NotifyLevel = "info"): void {
  const node = $("#toast");
  if (!node) return;
  node.classList.remove("toast--info", "toast--success", "toast--warning", "toast--error");
  node.classList.add(`toast--${level}`);
  node.setAttribute("role", level === "error" || level === "warning" ? "alert" : "status");
  node.setAttribute("aria-live", level === "error" || level === "warning" ? "assertive" : "polite");
  node.innerHTML = `${TOAST_ICONS[level]}<span class="toast-text">${escapeHtml(text)}</span><button type="button" class="toast-close" data-toast-close aria-label="Cerrar notificación">×</button>`;
  node.querySelector("[data-toast-close]")?.addEventListener("click", () => {
    window.clearTimeout(toastTimer);
    node.classList.remove("show");
  });
  node.classList.add("show");
  window.clearTimeout(toastTimer);
  const duration = level === "error" || level === "warning" ? 4400 : 3000;
  toastTimer = window.setTimeout(() => node.classList.remove("show"), duration);
}

export function initDismissibleMessages(): void {
  document.addEventListener("click", (event) => {
    const closeBtn = (event.target as Element).closest<HTMLElement>("[data-dismiss-message]");
    if (!closeBtn) return;
    closeBtn.closest(".message")?.remove();
  });
}

export function getStore<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    if (raw === null) return fallback;
    return (JSON.parse(raw) as T) ?? fallback;
  } catch {
    return fallback;
  }
}

export function saveStore(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    notify("No se pudo guardar en este navegador.");
  }
}

export function csrfToken(): string {
  const cookie = document.cookie
    .split("; ")
    .find((entry) => entry.startsWith("csrftoken="));
  if (cookie) {
    return decodeURIComponent(cookie.split("=")[1] ?? "");
  }
  const hiddenInput = $<HTMLInputElement>('input[name="csrfmiddlewaretoken"]');
  return hiddenInput?.value ?? "";
}
