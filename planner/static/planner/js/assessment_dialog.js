(() => {
  const dialog = document.getElementById('assessment-dialog');
  const content = document.getElementById('assessment-dialog-content');
  const confirmDialog = document.getElementById('assessment-confirm-dialog');
  if (!dialog || !content) return;

  const csrfToken = () => document.cookie.split('; ').find((row) => row.startsWith('csrftoken='))?.split('=')[1] || '';
  const loadForm = async (url) => {
    const response = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
    content.innerHTML = await response.text();
    window.initDateTimePickers?.(content);
    if (!dialog.open) dialog.showModal();
    updateCounter();
  };
  const updateCounter = (root = document) => {
    const note = root.querySelector('textarea[name="short_note"]');
    const counter = root.querySelector('[data-note-count]');
    if (note && counter) counter.textContent = String(note.value.length);
  };
  updateCounter();

  document.addEventListener('click', async (event) => {
    const link = event.target.closest('[data-assessment-dialog]');
    if (link) {
      event.preventDefault();
      await loadForm(link.href);
      return;
    }
    const close = event.target.closest('[data-close-assessment-dialog]');
    if (close) dialog.close();
    const del = event.target.closest('[data-delete-assessment]');
    if (del && confirmDialog) {
      confirmDialog.querySelector('#assessment-confirm-form').action = del.dataset.deleteAssessment;
      confirmDialog.querySelector('#assessment-delete-next').value = del.dataset.next || window.location.pathname;
      confirmDialog.showModal();
    }
    if (event.target.closest('[data-cancel-assessment-delete]')) confirmDialog?.close();
    const menuButton = event.target.closest('.assessment-menu-button');
    if (menuButton) {
      const menu = menuButton.nextElementSibling;
      const open = menu.hidden;
      document.querySelectorAll('.assessment-menu').forEach((item) => { item.hidden = true; });
      document.querySelectorAll('.assessment-menu-button').forEach((item) => item.setAttribute('aria-expanded', 'false'));
      menu.hidden = !open;
      menuButton.setAttribute('aria-expanded', String(open));
    } else if (!event.target.closest('.assessment-menu-wrap')) {
      document.querySelectorAll('.assessment-menu').forEach((item) => { item.hidden = true; });
    }
  });
  document.addEventListener('input', (event) => { if (event.target.matches('textarea[name="short_note"]')) updateCounter(event.target.closest('form')); });
  document.addEventListener('submit', async (event) => {
    const form = event.target.closest('[data-ajax-assessment-form]');
    if (!form) return;
    event.preventDefault();
    const data = new FormData(form);
    if (csrfToken()) data.set('csrfmiddlewaretoken', csrfToken());
    const response = await fetch(form.action, { method: 'POST', body: data, headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken() } });
    if (response.ok && response.headers.get('content-type')?.includes('application/json')) {
      dialog.close();
      window.location.reload();
      return;
    }
    content.innerHTML = await response.text();
    window.initDateTimePickers?.(content);
    updateCounter();
  });
  dialog?.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
})();
