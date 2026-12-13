(() => {
  const dialog = document.getElementById('note-dialog');
  const content = document.getElementById('note-dialog-content');
  const confirmDialog = document.getElementById('note-confirm-dialog');
  if (!dialog || !content) return;

  const csrfToken = () => document.cookie.split('; ').find((row) => row.startsWith('csrftoken='))?.split('=')[1] || '';
  const filterLectures = (root) => {
    const form = root.matches?.('[data-ajax-note-form], .note-form-card') ? root : root.querySelector('[data-ajax-note-form], .note-form-card');
    const subject = form?.querySelector('select[name="subject"]');
    const lecture = form?.querySelector('select[name="lecture"]');
    const mapElement = form?.querySelector('#note-lecture-subject-map');
    if (!subject || !lecture || !mapElement) return;
    const subjectMap = JSON.parse(mapElement.textContent || '{}');
    const selectedSubject = subject.value;
    lecture.disabled = !selectedSubject;
    Array.from(lecture.options).forEach((option) => {
      if (!option.value) return;
      option.hidden = !selectedSubject || String(subjectMap[option.value]) !== selectedSubject;
    });
    if (lecture.value && String(subjectMap[lecture.value]) !== selectedSubject) lecture.value = '';
  };
  const loadForm = async (url) => {
    const response = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
    content.innerHTML = await response.text();
    if (!dialog.open) dialog.showModal();
    filterLectures(content);
  };

  document.addEventListener('click', async (event) => {
    const link = event.target.closest('[data-note-dialog]');
    if (link) {
      event.preventDefault();
      await loadForm(link.href);
      return;
    }
    if (event.target.closest('[data-close-note-dialog]')) dialog.close();
    const deleteButton = event.target.closest('[data-delete-note]');
    if (deleteButton && confirmDialog) {
      const sourceForm = deleteButton.closest('form');
      const confirmForm = confirmDialog.querySelector('#note-confirm-form');
      confirmForm.action = sourceForm.action;
      confirmDialog.querySelector('#note-delete-next').value = sourceForm.querySelector('[name="next"]')?.value || window.location.pathname;
      confirmDialog.showModal();
    }
    if (event.target.closest('[data-cancel-note-delete]')) confirmDialog?.close();
  });
  document.addEventListener('change', (event) => {
    if (event.target.matches('.note-form-card select[name="subject"]')) filterLectures(event.target.closest('form'));
  });
  document.addEventListener('submit', async (event) => {
    const form = event.target.closest('[data-ajax-note-form]');
    if (!form) return;
    event.preventDefault();
    const data = new FormData(form);
    if (csrfToken()) data.set('csrfmiddlewaretoken', csrfToken());
    const response = await fetch(form.action, {
      method: 'POST',
      body: data,
      headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken() },
    });
    if (response.ok && response.headers.get('content-type')?.includes('application/json')) {
      dialog.close();
      window.location.reload();
      return;
    }
    content.innerHTML = await response.text();
    filterLectures(content);
  });
  dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
})();
