/*
 * Site-wide dropdown. Every single-choice <select> gets a styled control that
 * opens one shared menu. The real <select> stays in the page as the source of
 * truth (name, value, "change" event), so forms and other scripts keep working.
 * Selects added later (AJAX dialogs) are picked up automatically.
 * Add data-native-select to a <select> to leave it alone.
 */
(() => {
  // The menu must leave clipped dialogs, which needs the browser's top layer.
  if (!('popover' in HTMLElement.prototype)) return;

  const GAP = 5;
  const EDGE = 8;
  const MAX_HEIGHT = 320;
  const controls = new Map();
  let nextId = 1;

  const menu = document.createElement('div');
  menu.className = 'select-menu-list';
  menu.id = 'select-menu-list';
  menu.setAttribute('role', 'listbox');
  menu.popover = 'manual';

  let openControl = null;
  let items = [];
  let activeIndex = -1;
  let openedAt = null;
  let typed = '';
  let typedTimer = null;

  const plain = (text) => String(text || '').trim().replace(/\s+/g, ' ');
  const isHidden = (element) => element.hidden || element.parentElement?.closest('optgroup')?.hidden;
  const isDisabled = (option) => option.disabled || Boolean(option.closest('optgroup')?.disabled);

  const labelFor = (select) => {
    const explicit = select.getAttribute('aria-label');
    if (explicit) return explicit;
    return plain([...(select.labels || [])].map((label) => {
      const copy = label.cloneNode(true);
      copy.querySelectorAll('.select-menu, select').forEach((node) => node.remove());
      return copy.textContent;
    }).join(' '));
  };

  const errorText = (select) => (
    select.validity.valueMissing ? 'Please choose an option.' : select.validationMessage
  );

  const sync = (control) => {
    const { select, root, trigger, value, error } = control;
    const option = select.options[select.selectedIndex];
    value.textContent = option ? plain(option.label) || '\u00a0' : '\u00a0';
    root.hidden = select.hidden;

    const disabled = select.matches(':disabled');
    trigger.tabIndex = disabled ? -1 : 0;
    trigger.setAttribute('aria-disabled', String(disabled));
    trigger.setAttribute('aria-required', String(select.required));
    trigger.setAttribute('aria-label', labelFor(select));

    if (select.validity.valid) error.hidden = true;
    const field = select.closest('.has-error');
    const messages = field ? [...field.querySelectorAll('.field-error:not(.select-menu-error)')] : [];
    messages.forEach((message) => { message.id ||= `select-menu-message-${nextId++}`; });
    if (!error.hidden) messages.push(error);
    root.classList.toggle('is-invalid', Boolean(field) || !error.hidden);
    trigger.setAttribute('aria-invalid', String(Boolean(field) || !error.hidden));
    // Django may name an error element that the template does not render.
    const existing = (select.getAttribute('aria-describedby') || '').split(/\s+/).filter((id) => id && document.getElementById(id));
    const describedBy = [...new Set([...existing, ...messages.map((message) => message.id)])];
    if (describedBy.length) trigger.setAttribute('aria-describedby', describedBy.join(' '));
    else trigger.removeAttribute('aria-describedby');
  };

  const setActive = (index, { scroll = true, pointer = false } = {}) => {
    items[activeIndex]?.element.classList.remove('is-active');
    activeIndex = index;
    menu.classList.toggle('is-pointer', pointer);
    const item = items[index];
    if (!item) {
      openControl?.trigger.removeAttribute('aria-activedescendant');
      return;
    }
    item.element.classList.add('is-active');
    openControl.trigger.setAttribute('aria-activedescendant', item.element.id);
    if (scroll) item.element.scrollIntoView({ block: 'nearest' });
  };

  const makeItem = (option, select) => {
    const element = document.createElement('div');
    element.className = 'select-menu-option';
    element.id = `select-menu-option-${option.index}`;
    element.dir = 'auto';
    element.setAttribute('role', 'option');
    element.setAttribute('aria-selected', String(option.index === select.selectedIndex));
    element.textContent = plain(option.label) || '\u00a0';
    if (isDisabled(option)) element.setAttribute('aria-disabled', 'true');
    items.push({ option, element, disabled: isDisabled(option), text: plain(option.label).toLocaleLowerCase() });
    return element;
  };

  const fillMenu = (select) => {
    items = [];
    activeIndex = -1;
    const nodes = [];
    [...select.children].forEach((child) => {
      if (child.hidden) return;
      if (child.tagName === 'OPTION') nodes.push(makeItem(child, select));
      if (child.tagName !== 'OPTGROUP') return;
      const visible = [...child.querySelectorAll('option')].filter((option) => !isHidden(option));
      if (!visible.length) return;
      const group = document.createElement('div');
      group.setAttribute('role', 'group');
      group.setAttribute('aria-label', child.label);
      const heading = document.createElement('div');
      heading.className = 'select-menu-group';
      heading.setAttribute('aria-hidden', 'true');
      heading.textContent = child.label;
      group.append(heading, ...visible.map((option) => makeItem(option, select)));
      nodes.push(group);
    });
    menu.replaceChildren(...nodes);
  };

  const placeMenu = () => {
    const box = openControl.trigger.getBoundingClientRect();
    const viewWidth = document.documentElement.clientWidth;
    menu.style.minWidth = `${Math.min(box.width, viewWidth - EDGE * 2)}px`;
    menu.style.maxWidth = `${Math.min(Math.max(box.width, 380), viewWidth - EDGE * 2)}px`;
    menu.style.maxHeight = 'none';
    const wanted = Math.min(menu.offsetHeight, MAX_HEIGHT);
    const below = window.innerHeight - box.bottom - GAP - EDGE;
    const above = box.top - GAP - EDGE;
    const opensUp = below < wanted && above > below;
    const height = Math.max(Math.min(wanted, opensUp ? above : below), 60);
    menu.style.maxHeight = `${height}px`;
    menu.style.top = `${opensUp ? box.top - GAP - height : box.bottom + GAP}px`;
    menu.style.left = `${Math.max(EDGE, Math.min(box.left, viewWidth - EDGE - menu.offsetWidth))}px`;
    menu.classList.toggle('opens-up', opensUp);
  };

  const selectedItem = () => items.findIndex((item) => item.option.selected && !item.disabled);
  const step = (from, by) => {
    for (let index = from + by; index >= 0 && index < items.length; index += by) {
      if (!items[index].disabled) return index;
    }
    return from >= 0 && from < items.length ? from : -1;
  };

  const close = () => {
    if (!openControl) return;
    const { trigger, root } = openControl;
    openControl = null;
    window.clearTimeout(typedTimer);
    typed = '';
    trigger.setAttribute('aria-expanded', 'false');
    trigger.removeAttribute('aria-activedescendant');
    trigger.removeAttribute('aria-controls');
    root.classList.remove('is-open');
    if (menu.isConnected && menu.matches(':popover-open')) menu.hidePopover();
    menu.remove();
  };

  const open = (control, pointer = false) => {
    if (control.select.matches(':disabled')) return;
    close();
    sync(control);
    openControl = control;
    const { select, trigger, root } = control;
    fillMenu(select);
    menu.setAttribute('aria-label', labelFor(select));
    // Anything outside an open modal dialog is inert, so the menu goes inside it.
    (select.closest('dialog') || document.body).append(menu);
    menu.showPopover();
    placeMenu();
    openedAt = trigger.getBoundingClientRect();
    trigger.setAttribute('aria-expanded', 'true');
    trigger.setAttribute('aria-controls', menu.id);
    root.classList.add('is-open');
    // The outline around the active row is only needed for the keyboard.
    setActive(selectedItem() >= 0 ? selectedItem() : step(-1, 1), { pointer });
  };

  const choose = (index) => {
    const item = items[index];
    if (!item || item.disabled) return;
    const control = openControl;
    const { select } = control;
    const changed = select.selectedIndex !== item.option.index;
    close();
    if (!changed) return;
    select.selectedIndex = item.option.index;
    select.dispatchEvent(new Event('input', { bubbles: true }));
    select.dispatchEvent(new Event('change', { bubbles: true }));
  };

  const jumpTo = (character) => {
    window.clearTimeout(typedTimer);
    typedTimer = window.setTimeout(() => { typed = ''; }, 700);
    typed += character.toLocaleLowerCase();
    // Repeating one letter walks through the options that start with it.
    const repeated = [...typed].every((letter) => letter === typed[0]);
    const search = repeated ? typed[0] : typed;
    const start = Math.max(activeIndex, 0) + (repeated ? 1 : 0);
    const order = items.map((_, offset) => (start + offset) % items.length).filter((index) => !items[index].disabled);
    const match = order.find((index) => items[index].text.startsWith(search))
      ?? order.find((index) => items[index].text.includes(search));
    if (match !== undefined) setActive(match);
  };

  const onKeydown = (event, control) => {
    if (control.select.matches(':disabled') || event.ctrlKey || event.metaKey) return;
    const isOpen = openControl === control;
    const printable = event.key.length === 1 && !event.altKey && (event.key !== ' ' || (isOpen && typed));
    if (!isOpen) {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' ', 'Home', 'End'].includes(event.key) || printable) {
        event.preventDefault();
        open(control);
        if (event.key === 'Home') setActive(step(-1, 1));
        if (event.key === 'End') setActive(step(items.length, -1));
        if (printable) jumpTo(event.key);
      }
      return;
    }
    if (event.key === 'Tab') {
      // Keep the highlighted option and let focus move on as usual.
      choose(activeIndex);
      close();
      return;
    }
    if (event.key === 'Escape') {
      // Handled here, so a surrounding dialog stays open.
      event.preventDefault();
      event.stopPropagation();
      close();
      return;
    }
    const page = (by) => {
      let index = activeIndex;
      for (let count = 0; count < 8; count += 1) index = step(index, by);
      return index;
    };
    if (event.key === 'ArrowDown') setActive(step(activeIndex, 1));
    else if (event.key === 'ArrowUp' && event.altKey) choose(activeIndex);
    else if (event.key === 'ArrowUp') setActive(step(activeIndex, -1));
    else if (event.key === 'Home') setActive(step(-1, 1));
    else if (event.key === 'End') setActive(step(items.length, -1));
    else if (event.key === 'PageDown') setActive(page(1));
    else if (event.key === 'PageUp') setActive(page(-1));
    else if (printable) jumpTo(event.key);
    else if (event.key === 'Enter' || event.key === ' ') {
      if (activeIndex >= 0) choose(activeIndex);
      else close();
    } else return;
    event.preventDefault();
    event.stopPropagation();
  };

  // Setting select.value from a script fires no event, so watch the setters.
  const watchSetters = (control) => {
    ['value', 'selectedIndex'].forEach((name) => {
      const native = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, name);
      Object.defineProperty(control.select, name, {
        configurable: true,
        get() { return native.get.call(this); },
        set(next) {
          native.set.call(this, next);
          sync(control);
        },
      });
    });
  };

  const refresh = (control) => {
    sync(control);
    if (openControl !== control) return;
    if (control.select.matches(':disabled') || control.select.hidden) {
      close();
      return;
    }
    const activeOption = items[activeIndex]?.option;
    fillMenu(control.select);
    placeMenu();
    const index = items.findIndex((item) => item.option === activeOption && !item.disabled);
    setActive(index >= 0 ? index : selectedItem());
  };

  const enhance = (select) => {
    if (controls.has(select) || select.multiple || select.size > 1 || 'nativeSelect' in select.dataset) return;
    const hadFocus = document.activeElement === select;

    const root = document.createElement('div');
    root.className = 'select-menu';
    const trigger = document.createElement('div');
    trigger.className = 'select-menu-trigger';
    trigger.setAttribute('role', 'combobox');
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    const value = document.createElement('span');
    value.className = 'select-menu-value';
    value.dir = 'auto';
    const chevron = document.createElement('i');
    chevron.className = 'fa-solid fa-chevron-down';
    chevron.setAttribute('aria-hidden', 'true');
    trigger.append(value, chevron);
    const error = document.createElement('p');
    error.className = 'field-error select-menu-error';
    error.id = `select-menu-message-${nextId++}`;
    error.hidden = true;

    select.before(root);
    root.append(select, trigger, error);
    select.tabIndex = -1;
    select.setAttribute('aria-hidden', 'true');

    const control = { select, root, trigger, value, error };
    controls.set(select, control);
    watchSetters(control);

    trigger.addEventListener('click', (event) => {
      event.preventDefault();
      trigger.focus();
      if (openControl === control) close();
      else open(control, true);
    });
    trigger.addEventListener('keydown', (event) => onKeydown(event, control));
    trigger.addEventListener('blur', () => { if (openControl === control) close(); });
    // Labels, and scripts that focus the select, end up on the visible control.
    select.addEventListener('focus', () => trigger.focus());
    select.addEventListener('change', () => sync(control));
    select.addEventListener('invalid', (event) => {
      event.preventDefault();
      error.textContent = errorText(select);
      error.hidden = false;
      sync(control);
      if (select.form?.querySelector('input:invalid, select:invalid, textarea:invalid') === select) {
        window.setTimeout(() => trigger.focus());
      }
    });

    control.observer = new MutationObserver(() => refresh(control));
    control.observer.observe(select, {
      attributes: true,
      attributeFilter: ['disabled', 'hidden', 'required', 'label', 'selected', 'value', 'aria-label', 'aria-describedby'],
      characterData: true,
      childList: true,
      subtree: true,
    });
    sync(control);
    if (hadFocus) trigger.focus();
  };

  menu.addEventListener('mousedown', (event) => event.preventDefault());
  menu.addEventListener('mousemove', (event) => {
    const index = items.findIndex((item) => item.element === event.target.closest('.select-menu-option'));
    if (index >= 0 && index !== activeIndex && !items[index].disabled) setActive(index, { scroll: false, pointer: true });
  });
  menu.addEventListener('click', (event) => {
    event.stopPropagation();
    choose(items.findIndex((item) => item.element === event.target.closest('.select-menu-option')));
  });

  document.addEventListener('pointerdown', (event) => {
    if (openControl && !menu.contains(event.target) && !openControl.root.contains(event.target)) close();
  }, true);
  document.addEventListener('scroll', (event) => {
    if (!openControl || event.target === menu) return;
    const box = openControl.trigger.getBoundingClientRect();
    if (Math.abs(box.top - openedAt.top) > 1 || Math.abs(box.left - openedAt.left) > 1) close();
  }, true);
  window.addEventListener('resize', () => {
    if (!openControl) return;
    placeMenu();
    openedAt = openControl.trigger.getBoundingClientRect();
  });

  const syncAll = () => controls.forEach(sync);
  // Both run before the browser has finished restoring the old values.
  document.addEventListener('reset', () => window.setTimeout(syncAll));
  window.addEventListener('pageshow', () => window.setTimeout(syncAll));

  const start = () => {
    document.querySelectorAll('select').forEach(enhance);
    new MutationObserver((records) => {
      records.forEach((record) => record.addedNodes.forEach((node) => {
        if (node.nodeType !== Node.ELEMENT_NODE) return;
        if (node.matches('select')) enhance(node);
        else node.querySelectorAll('select').forEach(enhance);
      }));
      // Forget controls whose dialog content was replaced.
      if (!records.some((record) => record.removedNodes.length)) return;
      controls.forEach((control, select) => {
        if (select.isConnected) return;
        if (openControl === control) close();
        control.observer.disconnect();
        controls.delete(select);
      });
    }).observe(document.body, { childList: true, subtree: true });
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();
