(() => {
  const examDialog = document.getElementById("exam-dialog");
  const examContent = document.getElementById("exam-dialog-content");
  const confirmDialog = document.getElementById("exam-confirm-dialog");
  if (!examDialog || !examContent || !confirmDialog) return;

  document.addEventListener("click", async (event) => {
    const link = event.target.closest("a[data-exam-dialog]");
    if (link) {
      event.preventDefault();
      try {
        const response = await fetch(link.href, {
          headers: { "X-Requested-With": "XMLHttpRequest" },
        });
        if (!response.ok) throw new Error("Unable to load the exam form");
        examContent.innerHTML = await response.text();
        examDialog.showModal();
        examContent.querySelector("select, input")?.focus();
      } catch (error) {
        window.location.href = link.href;
      }
      return;
    }

    if (event.target.closest("[data-close-exam-dialog]")) {
      examDialog.close();
      return;
    }

    const deleteButton = event.target.closest("[data-confirm-exam-delete]");
    if (deleteButton) {
      event.preventDefault();
      const sourceForm = deleteButton.closest("form");
      const confirmForm = document.getElementById("exam-confirm-form");
      confirmForm.action = sourceForm.action;
      document.getElementById("exam-delete-next").value = sourceForm.elements.next.value;
      confirmDialog.showModal();
    }
  });

  document.querySelector("[data-cancel-exam-delete]").addEventListener("click", () => {
    confirmDialog.close();
  });

  confirmDialog.addEventListener("click", (event) => {
    if (event.target === confirmDialog) confirmDialog.close();
  });

  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("[data-ajax-exam-form]");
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
    examContent.innerHTML = await response.text();
    if (response.status === 422) {
      examContent.querySelector(".has-error select, .has-error input")?.focus();
    }
  });
})();
