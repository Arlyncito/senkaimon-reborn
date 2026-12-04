# SENKAIMON REBORN · Plan Maestro de Rework Integral (Nivel Estudio)

**Objetivo:** Elevar la plataforma SENKAIMON REBORN (Django 6 + Vite/Tailwind v4/TypeScript/Three.js + PostgreSQL) a calidad de estudio en diseño visual, UX/accesibilidad, arquitectura modular, cuentas y niveles de usuario, seguridad OWASP 2025, SEO técnico y rendimiento de base de datos, preservando al 100% las reglas de negocio existentes.

**Dirección de Diseño ("Precision Obsidian & Volt"):**
- **Paleta:** Obsidian Matte (`#0D100E`), Carbon Surface (`#161B17`), Alabaster Lab (`#F8F9F7`), Pure Surface (`#FFFFFF`), Volt Lime (`#9CE600` en oscuro) y Deep Moss Volt (`#3B6300` en claro). Contraste mínimo `>= 4.5:1` WCAG 2.2 AA en todo texto.
- **Tipografía:** `Space Grotesk` (Display), `Plus Jakarta Sans` (UI/Cuerpo), `JetBrains Mono` (Precios, SKU, especificaciones con `tabular-nums`).
- **Motion & 3D:** Transiciones exclusivas en `transform`/`opacity`, springs calibrados, `prefers-reduced-motion` estricto y escena Three.js modular con carga diferida (`dpr <= 1.5`, `IntersectionObserver`).

---

## Pilares Estratégicos

1. **Innovación Visual Integral (Storefront + Panel Admin):** Layouts editorial/bento, placeholders técnicos SVG por categoría, galería con zoom accesible, comparador con filtro de diferencias, configurador de PC con vista activa de componentes y medidor de consumo, cero estilos o scripts inline y partials reutilizables.
2. **Auditoría Total de Formularios, URLs y UX:** Validación inline accesible (`aria-describedby`, `aria-invalid`, `<label>` en todos los filtros), estados de carga anti-doble envío, confirmaciones mediante `<dialog>` no bloqueantes, búsqueda en vivo con popover navegable por teclado y URLs semánticas compatibles con rutas previas.
3. **Sistema de Niveles de Usuario (Clientes + Jerarquía Staff/Admin):**
   - Cuentas de cliente (registro, inicio de sesión, perfil, historial de pedidos y favoritos sincronizados).
   - Niveles progresivos configurables (`Tier`: **Bronce / Plata / Oro / Élite-VIP**) calculados por pedidos completados o gasto acumulado con ajuste manual por superusuario, insignias visuales y descuentos calculados estrictamente en servidor (`store/services.py`).
   - Integración coherente con la jerarquía interna (`store/access.py`: Superadmin, Gestores de inventario/pedidos, Moderadores de reseñas).
4. **Migración SQLite → PostgreSQL:**
   - Configuración `psycopg[binary]` + variables de entorno en `.env.example` (con fallback controlado para desarrollo sin motor local si aplica).
   - Índices B-Tree y GIN (para `Product.specs` JSONB y búsqueda), `select_for_update()` real sobre transacciones atómicas de inventario y pedidos, eliminación de todos los N+1.
   - Comando de gestión reproducible para migrar datos desde `db.sqlite3` a PostgreSQL sin pérdidas + `docker-compose.yml` opcional y verificación del entorno local.

---

## Fases de Ejecución y Equipo Responsable

### Etapa 1 — Fundaciones, Limpieza y Refactorización Inicial *(Completada)*
- **Agentes:** `@planner`, `@architect`, `@refactor-cleaner`, `@a11y-architect`, `@django-reviewer`, `@e2e-runner`.
- **Entregables:** Eliminación de archivos heredados Node/estáticos (`server.js`, `admin.html`, `index (1).html`, `uploads/`), división de `store/views.py` en `store/views/`, pipeline Vite + Tailwind v4 + TypeScript + Three.js, tokens WCAG AA, corrección de `<form>` anidado en `manage_products.html`, fix 500 en `admin_search`, `@ensure_csrf_cookie`, `69/69` tests y QA navegador Desktop/Móvil.

### Etapa 2 — Innovación Visual del Storefront + Formularios y URLs Públicas *(En ejecución)*
- **Agentes:** `@code-architect`, `@a11y-architect`, `@typescript-reviewer`.
- **Skills:** `ui-ux-pro-max`, `design-taste-frontend`, `frontend-design`, `liquid-glass-design`, `apple-design`, `make-interfaces-feel-better`, `motion-foundations`, `motion-patterns`, `3d-web-experience`, `web-design-guidelines`, `frontend-a11y`.
- **Entregables:** Partials reutilizables (`_pagination.html`, `_filter_errors.html`, `_review_stars.html`, `_product_placeholder.html`, `_product_data_attrs.html`), URLs semánticas (`/catalogo/`, `/ofertas/`, `/departamento/<code >/`, `/categoria/<slug>/`, `/configurador/`), popover de búsqueda en vivo, checkout con validación inline y tarjeta de confirmación, diálogo no bloqueante `#confirm-dialog`, placeholders vectoriales por categoría, galería con zoom accesible, comparador con filtro de diferencias, configurador interactivo mejorado y cero estilos/handlers inline en Storefront.

### Etapa 3 — Panel Operativo Admin + Sistema de Cuentas y Niveles de Usuario
- **Agentes:** `@architect`, `@django-reviewer`, `@security-reviewer`, `@a11y-architect`, `@performance-optimizer`.
- **Skills:** `django-patterns`, `django-security`, `django-tdd`, `backend-patterns`, `accessibility`, `webapp-testing`.
- **Entregables:**
  - Rediseño del Panel Admin (`admin_dashboard.html`, `manage_*.html`, `order_detail.html`, `form_page.html`), eliminación total de `onclick`/`onsubmit` y estilos inline (`--bar-width` vía progreso semántico/CSS), `<label>` accesibles en todos los filtros, corrección de `.table-wrap` en `manage_recharge_games.html` y modales no bloqueantes.
  - Eliminación de N+1 restantes (`manage_admin_roles`, `edit_recharge_game`, `component_catalog`, `dashboard`).
  - Modelos `CustomerProfile`, `LoyaltyTier` y `TierAuditEvent`, autenticación de clientes (`/cuenta/`), cálculo de beneficios por nivel en `store/services.py` y vista administrativa para gestionar niveles y clientes.

### Etapa 4 — Migración de Base de Datos: SQLite → PostgreSQL
- **Agentes:** `@database-reviewer`, `@django-build-resolver`, `@performance-optimizer`.
- **Skills:** `postgres-patterns`, `database-migrations`, `django-patterns`, `django-verification`.
- **Entregables:** Integración `psycopg[binary]` y configuración dual/entorno en `senkaimon/settings.py`, índices B-Tree y GIN en `store/models.py` + migraciones seguras, verificación y ejecución de migración de datos desde `db.sqlite3` a PostgreSQL (`manage.py migrate_sqlite_to_postgres` + `docker-compose.yml`), pruebas de concurrencia/transacciones.

### Etapa 5 — Hardening de Seguridad (OWASP 2025) y SEO Técnico Integral
- **Agentes:** `@security-reviewer`, `@seo-specialist`, `@e2e-runner`.
- **Skills:** `django-security`, `security-review`, `security-and-hardening`, `vulnerability-scanner`, `web-perimeter-owasp-2025-audit`, `seo-audit`, `e2e-testing`, `verification-before-completion`.
- **Entregables:** Rate limiting en `create_order`, `configurator_summary` y `search_suggestions`; rate limiting atómico en `create_review`; limpieza EXIF y validación estricta de imágenes subidas; headers HSTS, CSP y `LOGGING` en `settings.py`; `robots.txt`, `sitemap.xml`, `<link rel="canonical">`, `noindex` en utilidades/admin, OpenGraph, JSON-LD (`Product`, `Offer`, `AggregateRating`, `BreadcrumbList`) y verificación integral E2E en escritorio y móvil.
