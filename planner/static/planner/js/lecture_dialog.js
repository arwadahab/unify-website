(() => {
  const lectureDialog = document.getElementById("lecture-dialog");
  const lectureContent = document.getElementById("lecture-dialog-content");
  const confirmDialog = document.getElementById("lecture-confirm-dialog");
  document.addEventListener("change", (event) => {
    const select = event.target.closest('select[name="kind"]');
    if (!select) return;
    const form = select.closest(".lecture-form-card");
    const title = form?.querySelector("[data-lecture-form-title]");
    const save = form?.querySelector("[data-lecture-save-label]");
    const kind = select.selectedOptions[0]?.textContent.trim().toLowerCase();
    if (!kind) return;
    const action = form.dataset.editMode === "true" ? "Edit" : "Add";
    if (title) title.textContent = `${action} ${kind}`;
    if (save) save.textContent = `Save ${kind}`;
    const times = form.querySelector("[data-time-range]");
    if (times) times.dataset.timeRange = `${kind[0].toUpperCase()}${kind.slice(1)} time`;
  });
  if (!lectureDialog || !lectureContent || !confirmDialog) return;

  document.addEventListener("click", async (event) => {
    const link = event.target.closest("a[data-lecture-dialog]");
    if (link) {
      event.preventDefault();
      try {
        const response = await fetch(link.href, {
          headers: { "X-Requested-With": "XMLHttpRequest" },
        });
        if (!response.ok) throw new Error("Unable to load the lecture form");
        lectureContent.innerHTML = await response.text();
        lectureDialog.showModal();
        lectureContent.querySelector("select, input")?.focus();
      } catch (error) {
        window.location.href = link.href;
      }
      return;
    }

    if (event.target.closest("[data-close-lecture-dialog]")) {
      lectureDialog.close();
      return;
    }

    const deleteButton = event.target.closest("[data-confirm-delete]");
    if (deleteButton) {
      event.preventDefault();
      const sourceForm = deleteButton.closest("form");
      const confirmForm = document.getElementById("lecture-confirm-form");
      confirmForm.action = sourceForm.action;
      document.getElementById("lecture-delete-next").value = sourceForm.elements.next.value;
      confirmDialog.showModal();
    }
  });

  document.querySelector("[data-cancel-lecture-delete]").addEventListener("click", () => {
    confirmDialog.close();
  });

  confirmDialog.addEventListener("click", (event) => {
    if (event.target === confirmDialog) confirmDialog.close();
  });

  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("[data-ajax-lecture-form]");
    if (!form) return;
    event.preventDefault();

    const response = await fetch(form.action || window.location.href, {
      method: "POST",
      headers: {
        "X-Requested-With": "XMLHttpRequest",
        "X-CSRFToken": form.querySelector('[name="csrfmiddlewaretoken"]').value,
      },
      body: new FormData(form),
    });
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const result = await response.json();
      if (result.ok) window.location.href = result.redirect;
      return;
    }
    lectureContent.innerHTML = await response.text();
    if (response.status === 422) {
      lectureContent.querySelector(".has-error select, .has-error input")?.focus();
    }
  });
})();
