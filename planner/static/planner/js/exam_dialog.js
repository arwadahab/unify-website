(() => {
  const examDialog = document.getElementById("exam-dialog");
  const examContent = document.getElementById("exam-dialog-content");
  const confirmDialog = document.getElementById("exam-confirm-dialog");
  const initReminderPickers = (root) => {
    root.querySelectorAll("[data-reminder-picker]").forEach((picker) => {
      if (picker.dataset.initialized === "true") return;
      const select = picker.querySelector('select[name="remind_before_minutes"]');
      if (!select) return;
      picker.dataset.initialized = "true";
      select.classList.add("reminder-native");
      select.setAttribute("aria-hidden", "true");
      select.tabIndex = -1;

      const trigger = document.createElement("button");
      trigger.type = "button";
      trigger.className = "reminder-trigger";
      trigger.setAttribute("aria-haspopup", "listbox");
      trigger.setAttribute("aria-expanded", "false");
      trigger.setAttribute("aria-label", "Reminder");
      const label = document.createElement("span");
      const chevron = document.createElement("i");
      chevron.className = "fa-solid fa-chevron-down";
      chevron.setAttribute("aria-hidden", "true");
      trigger.append(label, chevron);

      const menu = document.createElement("div");
      menu.className = "reminder-menu";
      menu.setAttribute("role", "listbox");
      menu.hidden = true;
      const options = [...select.options].map((option) => {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "reminder-option";
        item.setAttribute("role", "option");
        item.dataset.value = option.value;
        item.textContent = option.textContent.trim();
        menu.append(item);
        return item;
      });

      const sync = () => {
        const selected = [...select.options].find((option) => option.value === select.value);
        label.textContent = selected ? selected.textContent.trim() : "No reminder";
        options.forEach((option) => option.setAttribute("aria-selected", String(option.dataset.value === select.value)));
      };
      const close = () => {
        menu.hidden = true;
        menu.classList.remove("opens-up");
        trigger.setAttribute("aria-expanded", "false");
      };

      trigger.addEventListener("click", () => {
        const shouldOpen = menu.hidden;
        document.querySelectorAll(".reminder-menu").forEach((otherMenu) => { otherMenu.hidden = true; otherMenu.classList.remove("opens-up"); });
        document.querySelectorAll(".reminder-trigger").forEach((otherTrigger) => otherTrigger.setAttribute("aria-expanded", "false"));
        if (shouldOpen) {
          const dialog = picker.closest("dialog");
          const availableBottom = dialog ? Math.min(window.innerHeight, dialog.getBoundingClientRect().bottom) : window.innerHeight;
          const roomBelow = availableBottom - trigger.getBoundingClientRect().bottom;
          menu.classList.toggle("opens-up", roomBelow < Math.min(230, menu.scrollHeight));
        }
        menu.hidden = !shouldOpen;
        trigger.setAttribute("aria-expanded", String(shouldOpen));
      });
      menu.addEventListener("click", (event) => {
        const option = event.target.closest("[role=option]");
        if (!option) return;
        select.value = option.dataset.value;
        select.dispatchEvent(new Event("change", { bubbles: true }));
        sync();
        close();
        trigger.focus();
      });
      trigger.addEventListener("keydown", (event) => {
        if (event.key === "Escape") close();
      });
      select.addEventListener("change", sync);
      picker.append(trigger, menu);
      sync();
    });
  };

  if (!examDialog || !examContent || !confirmDialog) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => initReminderPickers(document), { once: true });
    else initReminderPickers(document);
    return;
  }
  initReminderPickers(document);
  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-reminder-picker]")) return;
    document.querySelectorAll(".reminder-menu").forEach((menu) => { menu.hidden = true; menu.classList.remove("opens-up"); });
    document.querySelectorAll(".reminder-trigger").forEach((trigger) => trigger.setAttribute("aria-expanded", "false"));
  });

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
        initReminderPickers(examContent);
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
    initReminderPickers(examContent);
    if (response.status === 422) {
      examContent.querySelector(".has-error select, .has-error input")?.focus();
    }
  });
})();
