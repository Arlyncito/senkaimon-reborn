(() => {
  "use strict";

  const form = document.querySelector("#product-edit-form");
  if (!form) return;

  const category = document.querySelector("#id_category");
  const department = document.querySelector("#id_department");
  const section = document.querySelector("#category-specification-section");
  const fields = document.querySelector("#category-specification-fields");
  const fieldUrl = form.dataset.categoryFieldsUrl;
  const categoryUrl = form.dataset.categoryOptionsUrl;
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);

  function currentValues() {
    return new Map([...form.querySelectorAll("[name^='spec__']")].map((input) => [
      input.name,
      input.type === "checkbox" ? String(input.checked) : input.value,
    ]));
  }

  async function renderCategoryFields() {
    if (!category || !fields || !section) return;
    if (!category.value) {
      fields.replaceChildren();
      section.hidden = true;
      return;
    }

    const values = currentValues();
    const url = new URL(fieldUrl, window.location.href);
    url.pathname = url.pathname.replace(/\/0\/especificaciones\/$/, `/${category.value}/especificaciones/`);
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudieron cargar los campos de esta categoría.");

    fields.innerHTML = result.fields.map((field) => {
      const name = `spec__${field.key}`;
      const required = field.required ? "required" : "";
      const label = `${escapeHtml(field.label)}${field.required ? " *" : ""}`;
      const value = values.get(name) ?? "";
      let input;
      if (field.type === "choice") {
        input = `<select id="id_${name}" name="${name}" ${required}><option value="">Selecciona</option>${field.options.map((option) => `<option value="${escapeHtml(option)}" ${value === option ? "selected" : ""}>${escapeHtml(option)}</option>`).join("")}</select>`;
      } else if (field.type === "boolean") {
        input = `<select id="id_${name}" name="${name}" ${required}><option value="">Selecciona</option><option value="true" ${value === "true" ? "selected" : ""}>Sí</option><option value="false" ${value === "false" ? "selected" : ""}>No</option></select>`;
      } else if (field.type === "number") {
        input = `<input id="id_${name}" name="${name}" type="number" step="any" min="0" value="${escapeHtml(value)}" ${required}>`;
      } else {
        input = `<input id="id_${name}" name="${name}" type="text" maxlength="500" value="${escapeHtml(value)}" ${required}>`;
      }
      return `<label class="admin-field"><span>${label}</span>${input}</label>`;
    }).join("");
    section.hidden = !result.fields.length;
  }

  async function renderDepartmentCategories() {
    if (!category || !department || !categoryUrl) return;
    if (!department.value) {
      category.innerHTML = '<option value="">---------</option>';
      await renderCategoryFields();
      return;
    }
    const url = new URL(categoryUrl, window.location.href);
    url.searchParams.set("department", department.value);
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "No se pudieron cargar las categorías.");
    category.innerHTML = `<option value="">---------</option>${result.categories.map((item) =>
      `<option value="${escapeHtml(item.id)}">${escapeHtml(item.label)}</option>`
    ).join("")}`;
    await renderCategoryFields();
  }

  department?.addEventListener("change", () => {
    renderDepartmentCategories().catch((error) => {
      const notice = document.createElement("p");
      notice.className = "field-error";
      notice.textContent = error.message;
      fields?.replaceChildren(notice);
      if (section) section.hidden = false;
    });
  });

  category?.addEventListener("change", () => {
    renderCategoryFields().catch((error) => {
      const notice = document.createElement("p");
      notice.className = "field-error";
      notice.textContent = error.message;
      fields?.replaceChildren(notice);
      if (section) section.hidden = false;
    });
  });

  form.addEventListener("change", (event) => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || input.type !== "file" || !input.files?.[0]) return;
    const preview = input.closest(".product-image-form")?.querySelector(".admin-image-preview");
    if (!preview) return;
    if (preview.dataset.previewUrl) URL.revokeObjectURL(preview.dataset.previewUrl);
    preview.dataset.previewUrl = URL.createObjectURL(input.files[0]);
    preview.src = preview.dataset.previewUrl;
    preview.hidden = false;
  });
})();
