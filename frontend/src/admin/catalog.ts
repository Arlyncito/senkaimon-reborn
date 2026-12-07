import { $, $$, escapeHtml } from "../utils/dom";

interface SpecFieldDef {
  key: string;
  label: string;
  type: string;
  required: boolean;
  options: string[];
}

export function initAdminCatalogForm(): void {
  const form = $<HTMLFormElement>("#product-edit-form");
  if (!form) return;

  const category = $<HTMLSelectElement>("#id_category");
  const department = $<HTMLSelectElement>("#id_department");
  const section = $("#category-specification-section");
  const fields = $("#category-specification-fields");
  const fieldUrl = form.dataset.categoryFieldsUrl || "";
  const categoryUrl = form.dataset.categoryOptionsUrl || "";
  const progressPill = $("#editor-progress-pill");
  const dirtyStatus = $("#editor-dirty-status");

  let specController: AbortController | null = null;
  let deptController: AbortController | null = null;

  const updateProgress = () => {
    if (!progressPill) return;
    const requiredSelectors = ["#id_sku", "#id_name", "#id_department", "#id_category", "#id_price", "#id_condition_status", "#id_availability_status"];
    const total = requiredSelectors.length;
    const filled = requiredSelectors.filter((sel) => {
      const el = $<HTMLInputElement | HTMLSelectElement>(sel, form);
      return Boolean(el && el.value.trim());
    }).length;
    progressPill.textContent = `${filled}/${total} obligatorios`;
    progressPill.classList.toggle("is-complete", filled === total);
  };

  if (department && category && !department.value) {
    category.disabled = true;
    category.innerHTML = '<option value="">Primero elige un departamento</option>';
  }

  const currentValues = () =>
    new Map(
      $$<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>("[name^='spec__']", form).map(
        (input) => [
          input.name,
          input instanceof HTMLInputElement && input.type === "checkbox"
            ? String(input.checked)
            : input.value,
        ],
      ),
    );

  const renderCategoryFields = async () => {
    if (!category || !fields || !section) return;
    if (!category.value) {
      fields.replaceChildren();
      section.hidden = true;
      return;
    }

    specController?.abort();
    specController = new AbortController();

    const values = currentValues();
    const url = new URL(fieldUrl, window.location.href);
    url.pathname = url.pathname.replace(
      /\/0\/especificaciones\/$/,
      `/${encodeURIComponent(category.value)}/especificaciones/`,
    );
    const response = await fetch(url, {
      headers: { Accept: "application/json" },
      signal: specController.signal,
    });
    const result = (await response.json()) as { fields: SpecFieldDef[]; error?: string };
    if (!response.ok) {
      throw new Error(result.error || "No se pudieron cargar los campos de esta categoría.");
    }

    fields.innerHTML = result.fields
      .map((field) => {
        const safeKey = escapeHtml(field.key);
        const name = `spec__${safeKey}`;
        const required = field.required ? "required" : "";
        const label = `${escapeHtml(field.label)}${field.required ? " *" : ""}`;
        const value = values.get(name) ?? "";
        let input: string;
        if (field.type === "choice") {
          input = `<select id="id_${name}" name="${name}" ${required}><option value="">Selecciona</option>${field.options
            .map(
              (option) =>
                `<option value="${escapeHtml(option)}" ${value === option ? "selected" : ""}>${escapeHtml(option)}</option>`,
            )
            .join("")}</select>`;
        } else if (field.type === "boolean") {
          input = `<select id="id_${name}" name="${name}" ${required}><option value="">Selecciona</option><option value="true" ${value === "true" ? "selected" : ""}>Sí</option><option value="false" ${value === "false" ? "selected" : ""}>No</option></select>`;
        } else if (field.type === "number") {
          input = `<input id="id_${name}" name="${name}" type="number" step="any" min="0" value="${escapeHtml(value)}" ${required}>`;
        } else {
          input = `<input id="id_${name}" name="${name}" type="text" maxlength="500" value="${escapeHtml(value)}" ${required}>`;
        }
        return `<label class="admin-field" for="id_${name}"><span>${label}</span>${input}</label>`;
      })
      .join("");
    section.hidden = !result.fields.length;
  };

  const renderDepartmentCategories = async () => {
    if (!category || !department || !categoryUrl) return;
    if (!department.value) {
      category.disabled = true;
      category.innerHTML = '<option value="">Primero elige un departamento</option>';
      await renderCategoryFields();
      updateProgress();
      return;
    }

    category.disabled = false;
    deptController?.abort();
    deptController = new AbortController();

    const url = new URL(categoryUrl, window.location.href);
    url.searchParams.set("department", department.value);
    const response = await fetch(url, {
      headers: { Accept: "application/json" },
      signal: deptController.signal,
    });
    const result = (await response.json()) as {
      categories: Array<{ id: number; label: string }>;
      error?: string;
    };
    if (!response.ok) throw new Error(result.error || "No se pudieron cargar las categorías.");
    category.innerHTML = `<option value="">Selecciona una categoría</option>${result.categories
      .map((item) => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.label)}</option>`)
      .join("")}`;
    await renderCategoryFields();
    updateProgress();
  };

  const showFieldError = (error: unknown) => {
    if (error instanceof DOMException && error.name === "AbortError") return;
    const notice = document.createElement("p");
    notice.className = "field-error";
    notice.textContent = error instanceof Error ? error.message : "Error de carga.";
    fields?.replaceChildren(notice);
    if (section) section.hidden = false;
  };

  department?.addEventListener("change", () => {
    void renderDepartmentCategories().catch(showFieldError);
  });

  category?.addEventListener("change", () => {
    void renderCategoryFields().catch(showFieldError);
    updateProgress();
  });

  form.addEventListener("input", () => {
    updateProgress();
    if (dirtyStatus) {
      dirtyStatus.textContent = "Tienes cambios sin guardar";
      dirtyStatus.classList.add("is-dirty");
    }
  });

  form.addEventListener("change", (event) => {
    updateProgress();
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || input.type !== "file" || !input.files?.[0]) return;
    const preview =
      input.id === "id_image"
        ? $<HTMLImageElement>("#main-product-image-preview")
        : input.closest(".product-image-form")?.querySelector<HTMLImageElement>(".admin-image-preview");
    if (!preview) return;
    if (preview.dataset.previewUrl) URL.revokeObjectURL(preview.dataset.previewUrl);
    preview.dataset.previewUrl = URL.createObjectURL(input.files[0]);
    preview.src = preview.dataset.previewUrl;
    preview.hidden = false;
  });

  updateProgress();
}

initAdminCatalogForm();
