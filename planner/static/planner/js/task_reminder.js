(() => {
  const init = () => {
    document.querySelectorAll('.todo-add-form, .edit-task-card').forEach((form) => {
      const dueInput = form.querySelector('input[name="due_at"]');
      const reminderSelect = form.querySelector('select[name="remind_before_minutes"]');
      if (!dueInput || !reminderSelect) return;

      const sync = () => {
        const hasDueDate = Boolean(dueInput.value);
        reminderSelect.disabled = !hasDueDate;
        if (!hasDueDate) reminderSelect.value = '';
      };

      dueInput.addEventListener('change', sync);
      sync();
    });
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
