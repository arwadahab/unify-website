(() => {
  const dialog = document.getElementById('note-dialog');
  const addDialog = document.getElementById('note-add-dialog');
  const confirmDialog = document.getElementById('note-confirm-dialog');
  const confirmForm = document.getElementById('note-confirm-form');
  const snackbar = document.getElementById('note-snackbar');
  const titleInput = dialog?.querySelector('[data-editor-title]');
  const bodyInput = dialog?.querySelector('[data-editor-body]');
  const subjectHeading = dialog?.querySelector('[data-editor-subject]');
  const editorStatus = dialog?.querySelector('[data-editor-status]');
  const movePanel = dialog?.querySelector('[data-move-panel]');
  const moveSubjectSlot = dialog?.querySelector('[data-move-subject]');
  const moveLectureSlot = dialog?.querySelector('[data-move-lecture]');
  const moveLectureLabel = dialog?.querySelector('[data-move-lecture-label]');
  if (!dialog || !addDialog || !confirmDialog || !confirmForm || !titleInput || !bodyInput) return;

  let editor = null;
  let returnFocusTo = null;
  let activeDeleteCard = null;
  let pendingDeletion = null;
  let snackbarTimer = null;
  let debounceTimer = null;
  let moveLectureMap = {};
  let savePromise = null;

  const csrfToken = () => {
    const cookie = document.cookie.split('; ').find((row) => row.startsWith('csrftoken='));
    return cookie ? decodeURIComponent(cookie.split('=').slice(1).join('=')) : confirmForm.querySelector('[name="csrfmiddlewaretoken"]')?.value || '';
  };

  const showStatus = (message, isError = false) => {
    editorStatus.textContent = message;
    editorStatus.classList.toggle('is-error', isError);
  };

  const growBody = () => {
    bodyInput.style.height = 'auto';
    const limit = Math.max(220, Math.floor(window.innerHeight * 0.58));
    bodyInput.style.height = `${Math.min(bodyInput.scrollHeight, limit)}px`;
    bodyInput.style.overflowY = bodyInput.scrollHeight > limit ? 'auto' : 'hidden';
  };

  const filterAddLectures = (root) => {
    const form = root.matches?.('[data-ajax-note-form], .note-form-card') ? root : root.querySelector('[data-ajax-note-form], .note-form-card');
    const subject = form?.querySelector('select[name="subject"]');
    const lecture = form?.querySelector('select[name="lecture"]');
    const mapElement = form?.querySelector('#note-lecture-subject-map');
    if (!subject || !lecture || !mapElement) return;
    const subjectMap = JSON.parse(mapElement.textContent || '{}');
    const selectedSubject = subject.value;
    lecture.disabled = !selectedSubject;
    // A general note has no subject, so it cannot have a lecture either.
    const lectureField = lecture.closest('[data-lecture-field]');
    if (lectureField) lectureField.hidden = !selectedSubject;
    Array.from(lecture.options).forEach((option) => {
      if (!option.value) return;
      option.hidden = !selectedSubject || String(subjectMap[option.value]) !== selectedSubject;
    });
    if (lecture.value && String(subjectMap[lecture.value]) !== selectedSubject) lecture.value = '';
  };

  const editorValues = (subjectId = editor.subjectId, lectureId = editor.lectureId) => ({
    subject: subjectId,
    lecture: lectureId || '',
    title: titleInput.value,
    body: bodyInput.value,
    next: editor.card.dataset.noteNext || window.location.pathname,
  });

  const postEdit = async (values, keepalive = false) => {
    const data = new FormData();
    Object.entries(values).forEach(([key, value]) => data.set(key, value ?? ''));
    data.set('csrfmiddlewaretoken', csrfToken());
    const response = await fetch(editor.editUrl, {
      method: 'POST', body: data, credentials: 'same-origin', keepalive,
      headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken(), Accept: 'application/json' },
    });
    if (response.headers.get('content-type')?.includes('application/json')) {
      return { response, payload: await response.json() };
    }
    const html = await response.text();
    const parsed = new DOMParser().parseFromString(html, 'text/html');
    return { response, error: parsed.querySelector('.field-error')?.textContent.trim() || 'Could not save this note.' };
  };

  const updateCard = (card, payload) => {
    card.dataset.noteSubjectId = payload.subject.id ?? '';
    card.dataset.noteSubjectName = payload.subject.name;
    card.dataset.noteSubjectCode = payload.subject.code;
    card.dataset.noteTerm = payload.subject.term;
    card.dataset.noteLectureId = payload.lecture.id ?? '';
    card.dataset.noteLectureLabel = payload.lecture.label || '';
    card.dataset.noteTitle = payload.title || '';
    card.dataset.noteBody = payload.body;
    card.dataset.noteUpdatedAt = payload.updated_at;
    card.dataset.noteUpdatedLabel = payload.updated_label;
    const subject = card.querySelector('[data-card-subject]');
    subject.textContent = payload.subject.name;
    subject.hidden = !payload.subject.id;
    const title = card.querySelector('[data-card-title]');
    title.textContent = payload.title || '';
    title.hidden = !payload.title;
    card.querySelector('[data-card-body]').textContent = payload.body;
    card.querySelector('[data-card-lecture]').textContent = payload.lecture.label || '';
    card.querySelector('[data-card-term]').textContent = payload.subject.term;
    const updated = card.querySelector('[data-card-updated]');
    updated.dateTime = payload.updated_at;
    updated.textContent = `Last edited: ${payload.updated_label}`;
    card.setAttribute('aria-label', `Open note for ${payload.subject.name}`);
  };

  const normalized = (value) => String(value || '').trim().replace(/\s+/g, ' ').toLocaleLowerCase();
  const cardMatchesCurrentView = (card, payload) => {
    const subjectSection = card.closest('[data-subject-note-scope]');
    if (subjectSection && String(subjectSection.dataset.subjectNoteScope) !== String(payload.subject.id ?? '')) return false;
    const notesPage = document.querySelector('.notes-page');
    if (!notesPage) return true;
    const params = new URLSearchParams(window.location.search);
    const termScope = params.get('term') || notesPage.dataset.currentTerm;
    // General notes belong to every term.
    if (payload.subject.id && normalized(termScope) !== 'all' && normalized(termScope) !== normalized(payload.subject.term)) return false;
    if (params.get('subject') && params.get('subject') !== String(payload.subject.id || 'general')) return false;
    if (params.get('lecture') && params.get('lecture') !== String(payload.lecture.id || '')) return false;
    const scope = params.get('scope') || 'all';
    if (scope === 'whole' && payload.lecture.id) return false;
    if (scope === 'lecture' && !payload.lecture.id) return false;
    const query = normalized(params.get('q'));
    if (query && !normalized(`${payload.title} ${payload.body}`).includes(query)) return false;
    return true;
  };

  const decrementSubjectNoteCount = (card) => {
    const count = card.closest('[data-subject-note-scope]')?.querySelector('[data-subject-note-count]');
    if (count) count.textContent = String(Math.max(0, Number(count.textContent) - 1));
  };

  const showSnackbar = (message, undo = false) => {
    window.clearTimeout(snackbarTimer);
    snackbar.querySelector('[data-snackbar-message]').textContent = message;
    snackbar.querySelector('[data-undo-delete]').hidden = !undo;
    snackbar.hidden = false;
    snackbarTimer = window.setTimeout(() => { snackbar.hidden = true; }, 6000);
  };

  const restorePendingCard = () => {
    if (!pendingDeletion) return null;
    window.clearTimeout(pendingDeletion.timer);
    const pending = pendingDeletion;
    pendingDeletion = null;
    if (pending.marker.isConnected) pending.marker.replaceWith(pending.card);
    pending.card.hidden = false;
    return pending.card;
  };

  const sendDelete = (pending, keepalive = false) => {
    const data = new FormData();
    data.set('next', pending.card.dataset.noteNext || window.location.pathname);
    data.set('csrfmiddlewaretoken', csrfToken());
    return fetch(pending.card.dataset.noteDeleteUrl, {
      method: 'POST', body: data, credentials: 'same-origin', keepalive,
      headers: { 'X-CSRFToken': csrfToken() },
    });
  };

  const commitPendingDelete = async (keepalive = false) => {
    if (!pendingDeletion) return;
    window.clearTimeout(pendingDeletion.timer);
    const pending = pendingDeletion;
    pendingDeletion = null;
    pending.marker.remove();
    try {
      const response = await sendDelete(pending, keepalive);
      if (!response.ok) throw new Error('Delete failed');
      decrementSubjectNoteCount(pending.card);
      pending.card.remove();
    } catch (error) {
      pending.card.hidden = false;
      if (pending.marker.isConnected) pending.marker.replaceWith(pending.card);
      showSnackbar('Could not delete the note.', false);
    }
  };

  const queueDelete = (card) => {
    if (pendingDeletion) commitPendingDelete();
    const marker = document.createComment('note-delete-undo-point');
    card.before(marker);
    card.hidden = true;
    const pending = { card, marker, timer: null };
    pending.timer = window.setTimeout(() => commitPendingDelete(), 6000);
    pendingDeletion = pending;
    showSnackbar('Note deleted', true);
  };

  const openDeleteConfirmation = (card) => {
    activeDeleteCard = card;
    confirmForm.action = card.dataset.noteDeleteUrl;
    document.getElementById('note-delete-next').value = card.dataset.noteNext || window.location.pathname;
    confirmDialog.showModal();
  };

  const closeEditor = async () => {
    if (!editor) return;
    window.clearTimeout(debounceTimer);
    const saved = await saveEditor();
    if (!saved) return;
    returnFocusTo = editor.card;
    if (dialog.open) dialog.close();
  };

  const saveEditor = async (keepalive = false) => {
    if (!editor) return true;
    if (savePromise) {
      const previousSaveSucceeded = await savePromise;
      if (!previousSaveSucceeded) return false;
      if (!editor) return true;
    }
    if (bodyInput.value.trim() === '') {
      bodyInput.value = editor.savedBody;
      growBody();
      showStatus("Note can't be empty ? use Delete to remove it", true);
      showSnackbar("Note can't be empty ? use Delete to remove it", false);
    }
    const values = editorValues();
    if (values.body === editor.savedBody && values.title === editor.savedTitle) return true;
    savePromise = (async () => {
      try {
        const { response, payload, error } = await postEdit(values, keepalive);
        if (!response.ok || !payload?.ok) {
          showStatus(error || 'Could not save this note. Try again.', true);
          return false;
        }
        editor.savedBody = payload.body;
        editor.savedTitle = payload.title;
        editor.subjectId = payload.subject.id ?? '';
        editor.lectureId = payload.lecture.id || '';
        updateCard(editor.card, payload);
        dialog.querySelector('[data-last-edited]').textContent = `Last edited: ${payload.updated_label}`;
        showStatus('');
        return true;
      } catch (error) {
        showStatus('Could not save this note. Check your connection and try again.', true);
        return false;
      } finally {
        savePromise = null;
      }
    })();
    return savePromise;
  };

  const scheduleSave = () => {
    window.clearTimeout(debounceTimer);
    debounceTimer = window.setTimeout(() => saveEditor(), 1500);
  };

  const openEditor = (card) => {
    if (pendingDeletion?.card === card) return;
    window.clearTimeout(debounceTimer);
    editor = {
      card, editUrl: card.dataset.noteEditUrl, subjectId: card.dataset.noteSubjectId,
      lectureId: card.dataset.noteLectureId || '', savedTitle: card.dataset.noteTitle || '', savedBody: card.dataset.noteBody || '',
    };
    subjectHeading.textContent = card.dataset.noteSubjectName;
    titleInput.value = editor.savedTitle;
    bodyInput.value = editor.savedBody;
    dialog.querySelector('[data-last-edited]').textContent = `Last edited: ${card.dataset.noteUpdatedLabel || ''}`;
    editorStatus.textContent = '';
    movePanel.hidden = true;
    dialog.showModal();
    growBody();
    window.requestAnimationFrame(() => bodyInput.focus());
  };

  const filterMoveLectures = () => {
    if (!moveSubjectSlot || !moveLectureSlot) return;
    const subjectId = moveSubjectSlot.value;
    moveLectureSlot.disabled = !subjectId;
    moveLectureSlot.hidden = !subjectId;
    if (moveLectureLabel) moveLectureLabel.hidden = !subjectId;
    Array.from(moveLectureSlot.options).forEach((option) => {
      if (!option.value) return;
      option.hidden = !subjectId || String(moveLectureMap[option.value]) !== subjectId;
    });
    if (moveLectureSlot.value && String(moveLectureMap[moveLectureSlot.value]) !== subjectId) moveLectureSlot.value = '';
  };

  const openMovePanel = async () => {
    if (!editor) return;
    const saved = await saveEditor();
    if (!saved) return;
    const moveStatus = movePanel.querySelector('[data-move-status]');
    moveStatus.textContent = '';
    // Reload every time: the choices and selection depend on the open note.
    moveStatus.textContent = 'Loading subjects?';
    try {
      const response = await fetch(editor.editUrl, { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
      const html = await response.text();
      const parsed = new DOMParser().parseFromString(html, 'text/html');
      const sourceForm = parsed.querySelector('[data-ajax-note-form]');
      const sourceSubject = sourceForm?.querySelector('select[name="subject"]');
      const sourceLecture = sourceForm?.querySelector('select[name="lecture"]');
      if (!sourceSubject || !sourceLecture) throw new Error('Move controls unavailable');
      moveSubjectSlot.replaceChildren(...Array.from(sourceSubject.children).map((child) => child.cloneNode(true)));
      moveSubjectSlot.value = editor.subjectId;
      moveLectureSlot.replaceChildren(...Array.from(sourceLecture.children).map((child) => child.cloneNode(true)));
      moveLectureSlot.value = editor.lectureId;
      const map = parsed.querySelector('#note-lecture-subject-map');
      moveLectureMap = JSON.parse(map?.textContent || '{}');
      filterMoveLectures();
    } catch (error) {
      moveStatus.textContent = 'Could not load your subjects. Please try again.';
      return;
    }
    movePanel.hidden = false;
    moveStatus.textContent = '';
    moveSubjectSlot.focus();
  };

  const saveMove = async () => {
    // An empty value is the general note option; -1 means nothing is selected.
    if (!editor || moveSubjectSlot.selectedIndex < 0) return;
    const moveStatus = movePanel.querySelector('[data-move-status]');
    moveStatus.textContent = 'Moving?';
    try {
      const values = editorValues(moveSubjectSlot.value, moveLectureSlot.value);
      const { response, payload, error } = await postEdit(values);
      if (!response.ok || !payload?.ok) {
        moveStatus.textContent = error || 'Could not move this note.';
        return;
      }
      editor.savedTitle = payload.title;
      editor.savedBody = payload.body;
      editor.subjectId = payload.subject.id ?? '';
      editor.lectureId = payload.lecture.id || '';
      updateCard(editor.card, payload);
      if (!cardMatchesCurrentView(editor.card, payload)) {
        const card = editor.card;
        decrementSubjectNoteCount(card);
        card.remove();
        returnFocusTo = null;
        dialog.close();
        editor = null;
        showSnackbar('Note moved out of this view.', false);
        return;
      }
      subjectHeading.textContent = payload.subject.name;
      titleInput.value = payload.title;
      bodyInput.value = payload.body;
      movePanel.hidden = true;
      showStatus('');
      growBody();
    } catch (error) {
      moveStatus.textContent = 'Could not move this note. Check your connection and try again.';
    }
  };

  const focusableInDialog = () => Array.from(dialog.querySelectorAll('button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'))
    .filter((element) => !element.hidden && element.getClientRects().length);

  document.addEventListener('click', async (event) => {
    const addLink = event.target.closest('[data-note-dialog]');
    if (addLink) {
      event.preventDefault();
      const response = await fetch(addLink.href, { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
      const html = await response.text();
      const wrapper = document.createElement('div');
      wrapper.innerHTML = html;
      const form = wrapper.querySelector('[data-ajax-note-form]');
      if (!form) return;
      addDialog.querySelector('#note-add-content').replaceChildren(form);
      filterAddLectures(addDialog);
      addDialog.showModal();
      return;
    }
    if (event.target.closest('[data-close-note-dialog]')) {
      addDialog.close();
      return;
    }
    const deleteButton = event.target.closest('[data-note-delete-trigger]');
    if (deleteButton) {
      event.preventDefault();
      event.stopPropagation();
      const card = deleteButton.closest('[data-note-card]') || editor?.card;
      if (card) openDeleteConfirmation(card);
      return;
    }
    if (event.target.closest('[data-cancel-note-delete]')) {
      confirmDialog.close();
      return;
    }
    if (event.target.closest('[data-undo-delete]')) {
      const card = restorePendingCard();
      snackbar.hidden = true;
      if (card) card.focus();
      return;
    }
    if (event.target.closest('[data-open-move]')) {
      await openMovePanel();
      return;
    }
    if (event.target.closest('[data-cancel-move]')) {
      movePanel.hidden = true;
      dialog.querySelector('[data-open-move]').focus();
      return;
    }
    if (event.target.closest('[data-save-move]')) {
      await saveMove();
      return;
    }
    if (event.target.closest('[data-editor-close]')) {
      await closeEditor();
      return;
    }
    const card = event.target.closest('[data-note-card]');
    if (card && !event.target.closest('button, a, input, textarea, select, form')) openEditor(card);
  });

  document.addEventListener('keydown', (event) => {
    const card = event.target.closest?.('[data-note-card]');
    if (card && event.target === card && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      openEditor(card);
      return;
    }
    if (event.key === 'Tab' && dialog.open) {
      const elements = focusableInDialog();
      if (!elements.length) return;
      const first = elements[0];
      const last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  document.addEventListener('input', (event) => {
    if (event.target === titleInput || event.target === bodyInput) {
      if (event.target === bodyInput) growBody();
      scheduleSave();
    }
  });
  document.addEventListener('change', (event) => {
    if (event.target.matches('.note-form-card select[name="subject"]')) filterAddLectures(event.target.closest('form'));
  });
  moveSubjectSlot.addEventListener('change', filterMoveLectures);
  filterAddLectures(document);

  dialog.addEventListener('cancel', (event) => {
    event.preventDefault();
    closeEditor();
  });
  dialog.addEventListener('click', (event) => { if (event.target === dialog) closeEditor(); });
  dialog.addEventListener('close', () => {
    window.clearTimeout(debounceTimer);
    const card = returnFocusTo;
    returnFocusTo = null;
    editor = null;
    if (card?.isConnected && !card.hidden) window.requestAnimationFrame(() => card.focus());
    else document.querySelector('.notes-filters select, [data-notes-grid], .subject-notes-section [data-note-dialog]')?.focus?.();
  });

  confirmForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    confirmDialog.close();
    if (editor && editor.card === activeDeleteCard) {
      const saved = await saveEditor();
      if (!saved) return;
      returnFocusTo = null;
      dialog.close();
      editor = null;
    }
    if (activeDeleteCard) queueDelete(activeDeleteCard);
    activeDeleteCard = null;
  });

  document.addEventListener('submit', async (event) => {
    const addForm = event.target.closest('[data-ajax-note-form]');
    if (!addForm) return;
    event.preventDefault();
    const data = new FormData(addForm);
    data.set('csrfmiddlewaretoken', csrfToken());
    const response = await fetch(addForm.action, {
      method: 'POST', body: data, credentials: 'same-origin',
      headers: { 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken() },
    });
    if (response.ok && response.headers.get('content-type')?.includes('application/json')) {
      addDialog.close();
      window.location.reload();
      return;
    }
    const html = await response.text();
    const wrapper = document.createElement('div');
    wrapper.innerHTML = html;
    const form = wrapper.querySelector('[data-ajax-note-form]');
    if (form) {
      document.getElementById('note-add-content').replaceChildren(form);
      filterAddLectures(addDialog);
    }
  });

  window.addEventListener('pagehide', () => {
    window.clearTimeout(debounceTimer);
    if (pendingDeletion) commitPendingDelete(true);
    if (editor && (titleInput.value !== editor.savedTitle || bodyInput.value !== editor.savedBody)) saveEditor(true);
  });
})();
