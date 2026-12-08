import { $, $$, escapeHtml } from "../utils/dom";

interface TrendPoint {
  label: string;
  sales: number;
  orders: number;
  movements: number;
}

interface BreakdownPoint {
  label: string;
  total: number;
  units?: number;
}

interface StatusPoint {
  label: string;
  count: number;
  status: string;
}

interface DashboardChartsPayload {
  trend?: TrendPoint[];
  departments?: BreakdownPoint[];
  categories?: BreakdownPoint[];
  statuses?: StatusPoint[];
}

const STATUS_COLORS: Record<string, string> = {
  pending_contact: "#f59e0b",
  under_review: "#eab308",
  waiting_confirmation: "#3b82f6",
  paid: "#84cc16",
  confirmed: "#10b981",
  preparing: "#14b8a6",
  in_process: "#6366f1",
  completed: "#15803d",
  cancelled: "#ef4444",
};

const PALETTE = [
  "#84cc16",
  "#0d100e",
  "#16a34a",
  "#3b82f6",
  "#f59e0b",
  "#64748b",
  "#ec4899",
  "#14b8a6",
];

function sizeCanvas(canvas: HTMLCanvasElement): { ctx: CanvasRenderingContext2D; w: number; h: number } | null {
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(280, Math.round(rect.width || canvas.width || 600));
  const h = Math.max(210, Math.round(rect.height || canvas.height || 250));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function drawTrendChart(canvas: HTMLCanvasElement, data: TrendPoint[], metric: "sales" | "orders"): void {
  const sized = sizeCanvas(canvas);
  if (!sized) return;
  const { ctx, w, h } = sized;
  const pad = { top: 24, right: 16, bottom: 34, left: 54 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  if (!data.length) {
    ctx.fillStyle = "#64748b";
    ctx.font = "13px 'Plus Jakarta Sans', sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Sin datos en este período.", w / 2, h / 2);
    return;
  }

  const values = data.map((d) => (metric === "sales" ? d.sales : d.orders));
  const maxVal = Math.max(...values, metric === "sales" ? 10 : 4);
  const gridSteps = 4;

  ctx.font = "11px 'JetBrains Mono', monospace";
  ctx.strokeStyle = "#e2e8f0";
  ctx.fillStyle = "#64748b";
  ctx.lineWidth = 1;

  for (let i = 0; i <= gridSteps; i++) {
    const ratio = i / gridSteps;
    const y = pad.top + plotH - ratio * plotH;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + plotW, y);
    ctx.stroke();

    const tick = maxVal * ratio;
    const label = metric === "sales" ? `$${tick.toFixed(0)}` : String(Math.round(tick));
    ctx.textAlign = "right";
    ctx.fillText(label, pad.left - 8, y + 4);
  }

  const stepW = plotW / data.length;
  const barW = Math.min(34, Math.max(8, stepW * 0.56));
  const coords: Array<{ x: number; y: number }> = [];

  data.forEach((point, index) => {
    const val = metric === "sales" ? point.sales : point.orders;
    const cx = pad.left + stepW * index + stepW / 2;
    const barH = Math.max(val > 0 ? 3 : 0, (val / maxVal) * plotH);
    const y = pad.top + plotH - barH;
    coords.push({ x: cx, y });

    // Bar
    ctx.fillStyle = metric === "sales" ? "rgba(163, 230, 53, 0.72)" : "rgba(13, 16, 14, 0.18)";
    ctx.fillRect(cx - barW / 2, y, barW, barH);
    ctx.fillStyle = metric === "sales" ? "#4d7c0f" : "#0d100e";
    ctx.fillRect(cx - barW / 2, y, barW, Math.min(3, barH));

    // X labels (thin out when dense)
    const labelStride = data.length > 10 ? Math.ceil(data.length / 8) : 1;
    if (index % labelStride === 0 || index === data.length - 1) {
      ctx.fillStyle = "#475569";
      ctx.textAlign = "center";
      ctx.fillText(point.label, cx, h - 12);
    }
  });

  // Smooth overlay trend line
  if (coords.length > 1) {
    ctx.beginPath();
    coords.forEach((pt, idx) => {
      if (idx === 0) ctx.moveTo(pt.x, pt.y);
      else ctx.lineTo(pt.x, pt.y);
    });
    ctx.strokeStyle = "#0d100e";
    ctx.lineWidth = 2;
    ctx.stroke();

    coords.forEach((pt) => {
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, 3.2, 0, Math.PI * 2);
      ctx.fillStyle = "#a3e635";
      ctx.fill();
      ctx.strokeStyle = "#0d100e";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    });
  }
}

function drawHorizontalBars(canvas: HTMLCanvasElement, rows: BreakdownPoint[]): void {
  const sized = sizeCanvas(canvas);
  if (!sized) return;
  const { ctx, w, h } = sized;

  if (!rows.length) {
    ctx.fillStyle = "#64748b";
    ctx.font = "13px 'Plus Jakarta Sans', sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Sin ventas registradas en este intervalo.", w / 2, h / 2);
    return;
  }

  const visible = rows.slice(0, 6);
  const maxVal = Math.max(...visible.map((r) => r.total), 1);
  const labelW = Math.min(150, Math.round(w * 0.34));
  const valueW = 76;
  const barAreaW = Math.max(80, w - labelW - valueW - 24);
  const rowStep = (h - 20) / visible.length;
  const barH = Math.min(20, Math.max(12, rowStep * 0.52));

  ctx.font = "12px 'Plus Jakarta Sans', sans-serif";
  visible.forEach((row, idx) => {
    const cy = 12 + rowStep * idx + rowStep / 2;
    const shortLabel = row.label.length > 20 ? `${row.label.slice(0, 19)}…` : row.label;

    ctx.fillStyle = "#0f172a";
    ctx.textAlign = "left";
    ctx.fillText(shortLabel, 6, cy + 4);

    // Track
    ctx.fillStyle = "#f1f5f9";
    ctx.fillRect(labelW, cy - barH / 2, barAreaW, barH);

    // Fill
    const fillW = Math.max(row.total > 0 ? 4 : 0, (row.total / maxVal) * barAreaW);
    ctx.fillStyle = idx === 0 ? "#84cc16" : "#0d100e";
    ctx.fillRect(labelW, cy - barH / 2, fillW, barH);

    // Value
    ctx.fillStyle = "#334155";
    ctx.font = "11px 'JetBrains Mono', monospace";
    ctx.textAlign = "right";
    ctx.fillText(`$${row.total.toFixed(2)}`, w - 6, cy + 4);
    ctx.font = "12px 'Plus Jakarta Sans', sans-serif";
  });
}

function renderStatusDonut(container: HTMLElement, statuses: StatusPoint[]): void {
  const total = statuses.reduce((acc, s) => acc + s.count, 0);
  if (!total) {
    container.innerHTML = '<p class="admin-empty">Sin pedidos en el período.</p>';
    return;
  }

  const size = 172;
  const radius = 64;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;

  const circles = statuses
    .map((item, idx) => {
      const len = (item.count / total) * circumference;
      const color = STATUS_COLORS[item.status] || PALETTE[idx % PALETTE.length];
      const circle = `<circle cx="86" cy="86" r="${radius}" fill="none" stroke="${color}" stroke-width="22" stroke-dasharray="${len.toFixed(2)} ${(circumference - len).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 86 86)"></circle>`;
      offset += len;
      return circle;
    })
    .join("");

  const legend = statuses
    .map((item) => {
      const pct = Math.round((item.count / total) * 100);
      return `<li class="admin-donut-legend-item"><span class="admin-donut-key" data-status="${escapeHtml(item.status)}">●</span><span class="admin-donut-label">${escapeHtml(item.label)}</span><b>${item.count} <small>(${pct}%)</small></b></li>`;
    })
    .join("");

  container.innerHTML = `
    <div class="admin-donut-figure">
      <svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" role="img" aria-label="Distribución de pedidos por estado">
        <circle cx="86" cy="86" r="${radius}" fill="none" stroke="#f1f5f9" stroke-width="22"></circle>
        ${circles}
        <text x="86" y="82" text-anchor="middle" class="admin-donut-total">${total}</text>
        <text x="86" y="99" text-anchor="middle" class="admin-donut-sub">PEDIDOS</text>
      </svg>
    </div>
    <ul class="admin-donut-legend">${legend}</ul>
  `;

  // Apply dot stroke color using CSS custom attribute? Avoid inline style -> set SVG dot or CSS attribute!
  // Actually let's replace dot text with tiny crisp inline SVG circle using fill attribute (CSP-safe!).
  $$<HTMLElement>(".admin-donut-key", container).forEach((dot, idx) => {
    const st = dot.dataset.status || "";
    const color = STATUS_COLORS[st] || PALETTE[idx % PALETTE.length];
    dot.innerHTML = `<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="5" fill="${color}"/></svg>`;
  });
}

export function initDashboardCharts(): void {
  const payloadEl = $<HTMLScriptElement>("#admin-dashboard-charts");
  if (!payloadEl) return;

  let data: DashboardChartsPayload;
  try {
    data = JSON.parse(payloadEl.textContent || "{}") as DashboardChartsPayload;
  } catch {
    return;
  }

  const trendCanvas = $<HTMLCanvasElement>("#admin-chart-trend");
  const breakdownCanvas = $<HTMLCanvasElement>("#admin-chart-breakdown");
  const donutEl = $<HTMLElement>("#admin-chart-statuses");

  let trendMetric: "sales" | "orders" = "sales";
  let breakdownMode: "departments" | "categories" = "departments";

  const drawAll = (): void => {
    if (trendCanvas && data.trend) {
      drawTrendChart(trendCanvas, data.trend, trendMetric);
    }
    if (breakdownCanvas) {
      const rows = breakdownMode === "categories" ? data.categories || [] : data.departments || [];
      drawHorizontalBars(breakdownCanvas, rows);
    }
  };

  if (donutEl && data.statuses) {
    renderStatusDonut(donutEl, data.statuses);
  }
  drawAll();

  $$<HTMLButtonElement>("[data-trend-metric]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.trendMetric === "orders" ? "orders" : "sales";
      trendMetric = next;
      $$<HTMLButtonElement>("[data-trend-metric]").forEach((b) =>
        b.classList.toggle("is-active", b === btn),
      );
      if (trendCanvas && data.trend) drawTrendChart(trendCanvas, data.trend, trendMetric);
    });
  });

  $$<HTMLButtonElement>("[data-chart-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      breakdownMode = btn.dataset.chartMode === "categories" ? "categories" : "departments";
      $$<HTMLButtonElement>("[data-chart-mode]").forEach((b) =>
        b.classList.toggle("is-active", b === btn),
      );
      if (breakdownCanvas) {
        const rows = breakdownMode === "categories" ? data.categories || [] : data.departments || [];
        drawHorizontalBars(breakdownCanvas, rows);
      }
    });
  });

  let resizeTimer: number | undefined;
  window.addEventListener("resize", () => {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(drawAll, 140);
  });
}
