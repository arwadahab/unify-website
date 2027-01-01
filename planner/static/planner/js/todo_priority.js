(() => {
  const init = () => {
    document.querySelectorAll('.priority-picker').forEach((picker) => {
      const select = picker.querySelector('.priority-native');
      const trigger = picker.querySelector('.priority-trigger');
      const label = trigger.querySelector('span');
      const menu = picker.querySelector('.priority-menu');
      if (!select || !trigger || !label || !menu) return;

      const close = () => {
        menu.hidden = true;
        trigger.setAttribute('aria-expanded', 'false');
      };

      trigger.addEventListener('click', () => {
        const open = menu.hidden;
        document.querySelectorAll('.priority-menu').forEach((otherMenu) => { otherMenu.hidden = true; });
        document.querySelectorAll('.priority-trigger').forEach((otherTrigger) => otherTrigger.setAttribute('aria-expanded', 'false'));
        menu.hidden = !open;
        trigger.setAttribute('aria-expanded', String(open));
      });

      menu.addEventListener('click', (event) => {
        const option = event.target.closest('[data-priority]');
        if (!option) return;
        select.value = option.dataset.priority;
        label.textContent = option.textContent.trim();
        trigger.setAttribute('aria-label', `Priority: ${label.textContent}`);
        menu.querySelectorAll('[data-priority]').forEach((item) => item.setAttribute('aria-checked', String(item === option)));
        select.dispatchEvent(new Event('change', { bubbles: true }));
        close();
        trigger.focus();
      });

      trigger.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') close();
      });
    });

    document.addEventListener('click', (event) => {
      if (event.target.closest('.priority-picker')) return;
      document.querySelectorAll('.priority-menu').forEach((menu) => { menu.hidden = true; });
      document.querySelectorAll('.priority-trigger').forEach((trigger) => trigger.setAttribute('aria-expanded', 'false'));
    });
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
