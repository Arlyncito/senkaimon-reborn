import { $, $$, csrfToken, escapeHtml, notify } from "./dom";

interface FeedNotification {
  id: number;
  category_label: string;
  title: string;
  message: string;
  target_url: string;
  is_read: boolean;
  created_at: string;
}

export function initNotificationTray(): void {
  const wrap = $<HTMLElement>("[data-notif-wrap]");
  if (!wrap) return;

  const toggle = $<HTMLButtonElement>("[data-notif-toggle]", wrap);
  const tray = $<HTMLElement>("[data-notif-tray]", wrap);
  const list = $<HTMLElement>("[data-notif-list]", wrap);
  const markAllBtn = $<HTMLButtonElement>("[data-notif-mark-all]", wrap);
  const feedUrl = wrap.dataset.notifFeedUrl || "";
  const markAllUrl = wrap.dataset.notifMarkAllUrl || "";

  if (!toggle || !tray || !list) return;

  const syncBadges = (count: number): void => {
    const clean = Math.max(0, count);
    $$<HTMLElement>("[data-notif-badge], [data-notif-extra-badge], [data-perfil-unread-badge]").forEach(
      (badge) => {
        badge.textContent = clean > 99 ? "99+" : String(clean);
        badge.hidden = clean === 0;
      },
    );
    if (markAllBtn) markAllBtn.hidden = clean === 0;
  };

  const renderFeedItems = (items: FeedNotification[]): void => {
    if (!items.length) {
      list.innerHTML = '<p class="notif-tray-empty">No tienes alertas recientes.</p>';
      return;
    }
    const readUrl = markAllUrl;
    list.innerHTML = items
      .slice(0, 6)
      .map((item) => {
        const href = item.target_url.startsWith("/") && !item.target_url.startsWith("//")
          ? item.target_url
          : "/perfil/notificaciones/";
        return `
          <a
            class="notif-tray-item ${item.is_read ? "" : "is-unread"}"
            href="${escapeHtml(href)}"
            data-notif-item="${item.id}"
            data-notif-read-url="${escapeHtml(readUrl)}"
            data-notif-unread="${item.is_read ? "0" : "1"}"
          >
            <div class="notif-tray-item-top">
              <span class="notif-tray-cat">${escapeHtml(item.category_label)}</span>
              <time>${escapeHtml(item.created_at)}</time>
            </div>
            <b>${escapeHtml(item.title)}</b>
            <small>${escapeHtml(item.message)}</small>
          </a>
        `;
      })
      .join("");
  };

  const setOpen = (open: boolean): void => {
    tray.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open && feedUrl) {
      void fetch(feedUrl, { headers: { Accept: "application/json" } })
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (!data || typeof data.unread_count !== "number") return;
          syncBadges(data.unread_count);
          if (Array.isArray(data.notifications)) {
            renderFeedItems(data.notifications as FeedNotification[]);
          }
        })
        .catch(() => {
          // Keep server-rendered notifications if polling fails silently
        });
    }
  };

  toggle.addEventListener("click", (event) => {
    event.stopPropagation();
    setOpen(tray.hidden);
  });

  document.addEventListener("click", (event) => {
    if (!tray.hidden && !wrap.contains(event.target as Node)) {
      setOpen(false);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !tray.hidden) {
      setOpen(false);
      toggle.focus();
    }
  });

  markAllBtn?.addEventListener("click", async () => {
    if (!markAllUrl) return;
    markAllBtn.disabled = true;
    try {
      const response = await fetch(markAllUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
          "X-Requested-With": "XMLHttpRequest",
          "X-CSRFToken": csrfToken(),
        },
        body: JSON.stringify({ all: true }),
      });
      if (!response.ok) throw new Error("request failed");
      $$<HTMLElement>("[data-notif-item]", list).forEach((row) => {
        row.classList.remove("is-unread");
        row.dataset.notifUnread = "0";
      });
      syncBadges(0);
      notify("Notificaciones marcadas como leídas.", "success");
    } catch {
      notify("No se pudieron actualizar las notificaciones.", "error");
    } finally {
      markAllBtn.disabled = false;
    }
  });

  list.addEventListener("click", (event) => {
    const item = (event.target as Element).closest<HTMLAnchorElement>("[data-notif-item]");
    if (!item || item.dataset.notifUnread !== "1") return;
    const readUrl = item.dataset.notifReadUrl || markAllUrl;
    const notifId = Number(item.dataset.notifItem || 0);
    if (!readUrl || !notifId) return;
    item.classList.remove("is-unread");
    item.dataset.notifUnread = "0";
    void fetch(readUrl, {
      method: "POST",
      keepalive: true,
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "X-CSRFToken": csrfToken(),
      },
      body: JSON.stringify({ notification_id: notifId }),
    }).catch(() => {
      // Non-blocking mark-read before navigation
    });
  });
}
