/*
 * Site-wide date and time picker for <input type="datetime-local">,
 * <input type="date"> and <input type="time">. The input's type chooses the mode.
 * The real input stays in the page as the source of truth: same name, same
 * submitted format, and a "change" event when Done or Clear is used.
 * Two time inputs inside [data-time-range="Title"] share one panel.
 * Inputs added later (AJAX dialogs) are picked up automatically.
 */
(() => {
  // The panel must leave clipped dialogs, which needs the browser's top layer.
  if (!('popover' in HTMLElement.prototype)) return;

  const SELECTOR = 'input[type="datetime-local"], input[type="date"], input[type="time"]';
  const LOCALE = 'en-US';
  const DEFAULT_TIME = '23:59';
  const PRESETS = ['09:00', '12:00', '15:00', '18:00', '23:59'];
  const QUICK_DAYS = [['Today', 0], ['Tomorrow', 1], ['Next week', 7]];
  const RANGE_ERROR = 'End time must be after the start time.';
  const MODES = {
    'datetime-local': { title: 'Date & time', empty: 'Pick a date and time', missing: 'Enter a date and time.', icon: 'fa-regular fa-calendar' },
    date: { title: 'Date', empty: 'Pick a date', missing: 'Enter a date.', icon: 'fa-regular fa-calendar' },
    time: { title: 'Time', empty: 'Pick a time', missing: 'Enter a time.', icon: 'fa-regular fa-clock' },
  };
  const sheet = window.matchMedia('(max-width: 700px)');
  const nativeValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  const controls = new Map();
  let picker = null;
  let nextId = 1;

  // ---- Small helpers -------------------------------------------------------
  const pad = (number) => String(number).padStart(2, '0');
  const make = (tag, className = '', attributes = {}, text = '') => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (tag === 'button') element.type = 'button';
    Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, value));
    if (text) element.textContent = text;
    return element;
  };
  const icon = (name) => make('i', name, { 'aria-hidden': 'true' });
  const dateKey = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  const readDate = (value) => {
    const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
    return match ? new Date(+match[1], +match[2] - 1, +match[3]) : null;
  };
  const readTime = (value) => /(?:^|T)(\d{2}:\d{2})/.exec(value)?.[1] || '';
  const addDays = (date, days) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
  const addMonths = (date, months) => {
    const lastDay = new Date(date.getFullYear(), date.getMonth() + months + 1, 0).getDate();
    return new Date(date.getFullYear(), date.getMonth() + months, Math.min(date.getDate(), lastDay));
  };
  const timeText = (value) => {
    const [hour, minute] = value.split(':').map(Number);
    return `${hour % 12 || 12}:${pad(minute)} ${hour < 12 ? 'AM' : 'PM'}`;
  };
  const dateText = (date) => date.toLocaleDateString(LOCALE, {
    weekday: 'short', month: 'short', day: 'numeric',
    ...(date.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }),
  });
  const valueText = (value) => [readDate(value) && dateText(readDate(value)), readTime(value) && timeText(readTime(value))]
    .filter(Boolean).join(' · ');
  // Arabic and Persian digits are typed on some keyboards; store 0-9.
  const digits = (text) => text
    .replace(/[\u0660-\u0669]/g, (digit) => digit.charCodeAt(0) - 0x660)
    .replace(/[\u06f0-\u06f9]/g, (digit) => digit.charCodeAt(0) - 0x6f0)
    .replace(/\D/g, '');

  const labelFor = (input) => {
    const text = input.getAttribute('aria-label') || [...(input.labels || [])].map((label) => {
      const copy = label.cloneNode(true);
      copy.querySelectorAll('.dt-field').forEach((node) => node.remove());
      return copy.textContent;
    }).join(' ');
    return text.replace(/\(optional\)/i, '').trim().replace(/\s+/g, ' ') || MODES[input.type].title;
  };

  // ---- One hour : minute AM/PM group --------------------------------------
  const createTime = (label, value, onChange) => {
    const error = make('p', 'dt-error', { role: 'alert', id: `dt-message-${nextId++}` });
    error.hidden = true;
    const box = (name) => {
      const input = make('input', 'dt-number', {
        type: 'text', inputmode: 'numeric', autocomplete: 'off', maxlength: '2', placeholder: '--',
        enterkeyhint: 'done', 'aria-label': `${label} ${name}`, 'aria-describedby': error.id,
      });
      const button = (direction, word, desktop, mobile) => {
        const element = make('button', `dt-step dt-step-${word.toLowerCase()}`, { tabindex: '-1', 'aria-label': `${word} ${label.toLowerCase()} ${name}` });
        element.append(icon(`fa-solid ${desktop} dt-desktop`), icon(`fa-solid ${mobile} dt-mobile`));
        element.addEventListener('mousedown', (event) => event.preventDefault());
        element.addEventListener('click', () => step(input, direction));
        return element;
      };
      const wrap = make('div', 'dt-box');
      wrap.append(button(-1, 'Decrease', 'fa-chevron-down', 'fa-minus'), input, button(1, 'Increase', 'fa-chevron-up', 'fa-plus'));
      return { wrap, input };
    };
    const hour = box('hour');
    const minute = box('minute');
    const period = make('div', 'dt-period', { role: 'group', 'aria-label': `${label} AM or PM` });
    const periods = ['AM', 'PM'].map((name) => {
      const button = make('button', '', { 'aria-pressed': 'false' }, name);
      button.addEventListener('click', () => { setPeriod(name === 'PM'); changed(); });
      period.append(button);
      return button;
    });
    const row = make('div', 'dt-time-row', { role: 'group', 'aria-label': label });
    row.append(hour.wrap, make('span', 'dt-colon', { 'aria-hidden': 'true' }, ':'), minute.wrap, period);
    let isPM = false;

    const setPeriod = (pm) => {
      isPM = pm;
      periods.forEach((button, index) => button.setAttribute('aria-pressed', String(Boolean(index) === pm)));
    };
    const showError = (message = '', input = null) => {
      error.textContent = message;
      error.hidden = !message;
      [hour.input, minute.input].forEach((item) => {
        if (item === input) item.setAttribute('aria-invalid', 'true');
        else item.removeAttribute('aria-invalid');
      });
    };
    const write = (value24) => {
      const [hours, minutes] = value24 ? value24.split(':').map(Number) : [];
      hour.input.value = value24 ? pad(hours % 12 || 12) : '';
      minute.input.value = value24 ? pad(minutes) : '';
      setPeriod(value24 ? hours >= 12 : false);
      showError();
    };
    // Check what was typed and tidy it (7 -> 07, 18 -> 06 PM, 0 -> 12 AM).
    // Returns an error message, and leaves invalid text as it was typed.
    const settleHour = () => {
      const text = hour.input.value;
      if (!text) return '';
      const number = Number(text);
      if (number > 23) return 'Hour must be 1 to 12.';
      if (number === 0) setPeriod(false);
      if (number > 12) setPeriod(true);
      hour.input.value = pad(number % 12 || 12);
      if (!minute.input.value) minute.input.value = '00';
      return '';
    };
    const settleMinute = () => {
      const text = minute.input.value;
      if (!text) return '';
      if (Number(text) > 59) return 'Minutes must be 00 to 59.';
      minute.input.value = pad(text);
      return '';
    };
    const settle = () => {
      const hourError = settleHour();
      const minuteError = settleMinute();
      if (hourError) showError(hourError, hour.input);
      else if (minuteError) showError(minuteError, minute.input);
      else showError();
      return !hourError && !minuteError;
    };
    // null: not valid yet, '': empty, otherwise "HH:MM" in 24-hour time.
    const read = () => {
      const [hours, minutes] = [hour.input.value, minute.input.value];
      if (!hours && !minutes) return '';
      if (!hours || !minutes || Number(hours) < 1 || Number(hours) > 12 || Number(minutes) > 59) return null;
      return `${pad((Number(hours) % 12) + (isPM ? 12 : 0))}:${pad(minutes)}`;
    };
    const changed = () => {
      settle();
      onChange();
    };
    const step = (input, direction) => {
      if (!settle() && input.getAttribute('aria-invalid')) input.value = '';
      const current = input.value === '' ? null : Number(input.value);
      if (input === hour.input) {
        // Stays in the same half of the day, like the browser's own time field.
        input.value = pad(current === null ? 9 : ((current - 1 + direction + 12) % 12) + 1);
      } else {
        const next = current === null ? 0 : current + direction * 5;
        input.value = pad(next > 59 ? 0 : next < 0 ? 55 : next);
      }
      if (document.activeElement === input) input.select();
      changed();
    };
    const paste = (event) => {
      const text = (event.clipboardData?.getData('text') || '').trim();
      const match = /^(\d{1,2}):(\d{2})(?::\d{2})?\s*([ap])?\.?m?\.?$/i.exec(text);
      if (!match) return;
      event.preventDefault();
      const [hours, minutes] = [Number(match[1]), Number(match[2])];
      const half = match[3]?.toLowerCase();
      if (hours > 23 || minutes > 59 || (half && (hours < 1 || hours > 12))) {
        showError('That is not a valid time.', event.target);
        return;
      }
      if (half) setPeriod(half === 'p');
      hour.input.value = String(hours);
      minute.input.value = pad(minutes);
      changed();
    };

    [hour.input, minute.input].forEach((input) => {
      const isHour = input === hour.input;
      input.addEventListener('focus', () => input.select());
      input.addEventListener('click', () => input.select());
      input.addEventListener('paste', paste);
      input.addEventListener('input', (event) => {
        input.value = digits(input.value).slice(0, 2);
        showError();
        const typing = !event.inputType?.startsWith('delete');
        // Wait for two digits, so "45" is an error and never becomes 04:05.
        if (!typing || input.value.length < 2) {
          onChange();
          return;
        }
        changed();
        if (isHour && !input.hasAttribute('aria-invalid')) minute.input.focus();
      });
      input.addEventListener('blur', () => changed());
      input.addEventListener('keydown', (event) => {
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        const latin = /^[a-z]$/i.test(event.key);
        const letter = latin ? event.key.toLowerCase() : { KeyA: 'a', KeyP: 'p' }[event.code];
        if (event.key === 'ArrowUp' || event.key === 'ArrowDown') step(input, event.key === 'ArrowUp' ? 1 : -1);
        else if (letter === 'a' || letter === 'p') { setPeriod(letter === 'p'); changed(); }
        else if (event.key === ':' && isHour) minute.input.focus();
        else if (event.key === 'Enter') done();
        else return;
        event.preventDefault();
      });
    });

    write(value);
    return { label, row, error, hour: hour.input, minute: minute.input, read, write, settle, showError };
  };

  // ---- Calendar ------------------------------------------------------------
  const createCalendar = (selected, onPick) => {
    let chosen = selected;
    let focused = selected || readDate(dateKey(new Date()));
    const root = make('div', 'dt-calendar');
    const title = make('strong', 'dt-month', { 'aria-live': 'polite', id: 'dt-month' });
    const heading = make('div', 'dt-month-row');
    const grid = make('div', 'dt-grid', { role: 'grid', 'aria-labelledby': 'dt-month' });
    const quick = make('div', 'dt-quick');
    const error = make('p', 'dt-error', { role: 'alert' });
    error.hidden = true;

    const focusDay = () => grid.querySelector('[tabindex="0"]')?.focus({ preventScroll: true });
    const render = () => {
      const today = dateKey(new Date());
      const month = focused.getMonth();
      const first = new Date(focused.getFullYear(), month, 1);
      const start = addDays(first, -first.getDay());
      title.textContent = first.toLocaleDateString(LOCALE, { month: 'long', year: 'numeric' });
      const names = make('div', 'dt-week dt-week-names', { role: 'row' });
      for (let day = 0; day < 7; day += 1) {
        const date = addDays(start, day);
        names.append(make('span', '', { role: 'columnheader', 'aria-label': date.toLocaleDateString(LOCALE, { weekday: 'long' }) }, date.toLocaleDateString(LOCALE, { weekday: 'short' })));
      }
      const weeks = Array.from({ length: 6 }, (_, week) => {
        const row = make('div', 'dt-week', { role: 'row' });
        for (let day = 0; day < 7; day += 1) {
          const date = addDays(start, week * 7 + day);
          const key = dateKey(date);
          const button = make('button', 'dt-day', {
            role: 'gridcell', 'data-date': key,
            tabindex: key === dateKey(focused) ? '0' : '-1',
            'aria-selected': String(Boolean(chosen) && key === dateKey(chosen)),
            'aria-label': date.toLocaleDateString(LOCALE, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }),
          }, String(date.getDate()));
          if (key === today) button.setAttribute('aria-current', 'date');
          button.classList.toggle('is-outside', date.getMonth() !== month);
          row.append(button);
        }
        return row;
      });
      grid.replaceChildren(names, ...weeks);
    };
    const pick = (date) => {
      chosen = date;
      focused = date;
      error.hidden = true;
      render();
      onPick();
    };
    const arrow = (months, name, symbol) => {
      const button = make('button', 'dt-icon-button', { 'aria-label': name });
      button.append(icon(`fa-solid ${symbol}`));
      button.addEventListener('click', () => { focused = addMonths(focused, months); render(); });
      return button;
    };

    heading.append(title, arrow(-1, 'Previous month', 'fa-chevron-left'), arrow(1, 'Next month', 'fa-chevron-right'));
    QUICK_DAYS.forEach(([name, days]) => {
      const button = make('button', 'dt-chip', {}, name);
      button.addEventListener('click', () => pick(addDays(new Date(), days)));
      quick.append(button);
    });
    grid.addEventListener('click', (event) => {
      const day = event.target.closest('.dt-day');
      if (!day) return;
      pick(readDate(day.dataset.date));
      focusDay();
    });
    grid.addEventListener('keydown', (event) => {
      const moves = {
        ArrowLeft: () => addDays(focused, -1),
        ArrowRight: () => addDays(focused, 1),
        ArrowUp: () => addDays(focused, -7),
        ArrowDown: () => addDays(focused, 7),
        Home: () => addDays(focused, -focused.getDay()),
        End: () => addDays(focused, 6 - focused.getDay()),
        PageUp: () => addMonths(focused, event.shiftKey ? -12 : -1),
        PageDown: () => addMonths(focused, event.shiftKey ? 12 : 1),
      };
      if (!moves[event.key]) return;
      event.preventDefault();
      focused = moves[event.key]();
      render();
      focusDay();
    });
    render();
    root.append(heading, grid, quick, error);
    return {
      root,
      focusDay,
      get value() { return chosen; },
      showError(message) { error.textContent = message; error.hidden = false; },
    };
  };

  // ---- Panel ---------------------------------------------------------------
  const place = () => {
    if (!picker) return;
    const { host, card, control } = picker;
    if (sheet.matches) {
      // Follow the visible area, so Done stays above an open phone keyboard.
      const view = window.visualViewport;
      host.style.top = `${view?.offsetTop || 0}px`;
      host.style.height = `${view?.height || window.innerHeight}px`;
      card.style.top = '';
      card.style.left = '';
      return;
    }
    host.style.top = '';
    host.style.height = '';
    const box = control.trigger.getBoundingClientRect();
    const [width, height] = [card.offsetWidth, card.offsetHeight];
    const below = box.bottom + 6;
    const above = box.top - 6 - height;
    const top = below + height <= window.innerHeight - 8 ? below : above >= 8 ? above : window.innerHeight - 8 - height;
    card.style.top = `${Math.max(8, top)}px`;
    card.style.left = `${Math.max(8, Math.min(box.left, document.documentElement.clientWidth - 8 - width))}px`;
  };

  const close = (returnFocus = true) => {
    if (!picker) return;
    const { host, members, control } = picker;
    picker = null;
    members.forEach((member) => member.trigger.setAttribute('aria-expanded', 'false'));
    members.forEach((member) => member.root.classList.remove('is-open'));
    if (host.isConnected && host.matches(':popover-open')) host.hidePopover();
    host.remove();
    if (returnFocus && control.trigger.isConnected) control.trigger.focus();
  };

  const clearAll = () => {
    const { members } = picker;
    close();
    members.forEach((member) => commit(member, ''));
  };

  const done = () => {
    const { members, times, calendar } = picker;
    if (calendar && !calendar.value) {
      calendar.showError('Pick a date first.');
      calendar.focusDay();
      return;
    }
    const values = [];
    for (let index = 0; index < times.length; index += 1) {
      const time = times[index];
      const valid = time.settle();
      const value = valid ? time.read() : null;
      const needed = Boolean(calendar) || members[index].input.required;
      if (value === null || (value === '' && needed)) {
        if (valid) time.showError('Enter a time.', time.hour.value ? time.minute : time.hour);
        picker.card.querySelector('[aria-invalid="true"]')?.focus();
        return;
      }
      values.push(value);
    }
    if (!checkRange()) {
      times[1].hour.focus();
      return;
    }
    const day = calendar ? dateKey(calendar.value) : '';
    close();
    members.forEach((member, index) => {
      if (member.input.type === 'datetime-local') commit(member, `${day}T${values[0]}`);
      else commit(member, member.input.type === 'date' ? day : values[index]);
    });
  };

  // Warn when a start and an end are both complete but in the wrong order.
  const checkRange = () => {
    const { times, rangeError } = picker;
    if (times.length < 2) return true;
    const [start, end] = times.map((time) => time.read());
    const wrong = Boolean(start && end && end <= start);
    if (rangeError.hidden === wrong) {
      rangeError.textContent = wrong ? RANGE_ERROR : '';
      rangeError.hidden = !wrong;
      place();
    }
    return !wrong;
  };

  const open = (control) => {
    if (control.input.disabled || control.input.readOnly) return;
    close(false);
    const { input } = control;
    const mode = MODES[input.type];
    const range = input.type === 'time' ? input.closest('[data-time-range]') : null;
    const members = range
      ? [...range.querySelectorAll('input[type="time"]')].map((item) => controls.get(item)).filter(Boolean)
      : [control];
    const title = range?.dataset.timeRange || (input.type === 'time' ? labelFor(input) : mode.title);

    const host = make('div', 'dt-host');
    host.popover = 'manual';
    const card = make('div', `dt-card dt-card-${input.type}${members.length > 1 ? ' dt-card-range' : ''}`, {
      role: 'dialog', 'aria-modal': 'true', 'aria-label': range ? title : labelFor(input), tabindex: '-1',
    });
    const body = make('div', 'dt-body');
    const head = make('header', 'dt-head');
    const names = make('div', 'dt-names');
    names.append(make('strong', 'dt-title', {}, title));
    if (members.length > 1) names.append(make('span', 'dt-subtitle', {}, 'Set a start and end time.'));
    const button = (className, text, action) => {
      const element = make('button', className, {}, text);
      element.addEventListener('click', action);
      return element;
    };
    const dismiss = button('dt-icon-button dt-dismiss', '', () => close());
    dismiss.setAttribute('aria-label', 'Close without saving');
    dismiss.append(icon('fa-solid fa-xmark'));
    head.append(names, button('dt-text-button dt-mobile', 'Clear', clearAll), dismiss);
    const foot = make('footer', 'dt-foot');
    foot.append(button('dt-text-button dt-desktop', 'Clear', clearAll), button('dt-done', 'Done', done));
    card.append(make('span', 'dt-handle', { 'aria-hidden': 'true' }), head, body, foot);
    host.append(card);

    const calendar = input.type === 'time' ? null : createCalendar(readDate(input.value), () => {});
    if (calendar) body.append(calendar.root);
    const chips = [];
    const timeChanged = () => {
      if (!picker) return;
      chips.forEach((chip) => chip.setAttribute('aria-pressed', String(chip.dataset.time === times[0].read())));
      checkRange();
    };
    const times = input.type === 'date' ? [] : members.map((member) => {
      const fallback = calendar ? DEFAULT_TIME : '';
      return createTime(calendar ? 'Time' : labelFor(member.input), readTime(member.input.value) || fallback, timeChanged);
    });
    const rangeError = make('p', 'dt-error', { role: 'alert' });
    rangeError.hidden = true;
    if (times.length) {
      const section = make('div', 'dt-times');
      times.forEach((time) => {
        const group = make('div', 'dt-time');
        // With a single time-only field the panel title already names it.
        if (calendar || times.length > 1) group.append(make('span', 'dt-label', { 'aria-hidden': 'true' }, time.label));
        group.append(time.row, time.error);
        section.append(group);
      });
      body.append(section);
      if (calendar) {
        const presets = make('div', 'dt-presets', { role: 'group', 'aria-label': 'Common times' });
        PRESETS.forEach((value) => {
          const chip = make('button', 'dt-chip', { 'data-time': value, 'aria-pressed': 'false' }, timeText(value));
          chip.addEventListener('click', () => { times[0].write(value); timeChanged(); });
          chips.push(chip);
          presets.append(chip);
        });
        body.append(presets);
      }
      body.append(rangeError);
    }

    host.addEventListener('click', (event) => { if (event.target === host) close(); });
    // The panel lives outside the form; its events are not the page's business.
    ['click', 'input', 'change'].forEach((name) => host.addEventListener(name, (event) => event.stopPropagation()));

    picker = { host, card, control, members, times, calendar, rangeError };
    // Anything outside an open modal dialog is inert, so the panel goes inside it.
    (input.closest('dialog') || document.body).append(host);
    host.showPopover();
    place();
    timeChanged();
    members.forEach((member) => member.trigger.setAttribute('aria-expanded', 'true'));
    control.root.classList.add('is-open');
    if (calendar) calendar.focusDay();
    else if (sheet.matches) card.focus(); // Do not pop up the phone keyboard at once.
    else times[members.indexOf(control)].hour.focus();
  };

  // ---- Closed field --------------------------------------------------------
  const sync = (control) => {
    const { input, root, trigger, text, clear, error } = control;
    const mode = MODES[input.type];
    const shown = valueText(input.value);
    const name = labelFor(input);
    text.textContent = shown || mode.empty;
    root.classList.toggle('is-filled', Boolean(shown));
    root.hidden = input.hidden;
    trigger.disabled = input.disabled;
    trigger.setAttribute('aria-label', `${name}${input.required ? ', required' : ''}: ${shown || mode.empty}`);
    clear.hidden = !shown || input.disabled;
    clear.setAttribute('aria-label', `Clear ${name.toLowerCase()}`);

    if (input.validity.valid) error.hidden = true;
    const field = input.closest('.has-error');
    const messages = field ? [...field.querySelectorAll('.field-error:not(.dt-field-error)')] : [];
    messages.forEach((message) => { message.id ||= `dt-message-${nextId++}`; });
    if (!error.hidden) messages.push(error);
    root.classList.toggle('is-invalid', Boolean(field) || !error.hidden);
    if (messages.length) trigger.setAttribute('aria-describedby', messages.map((message) => message.id).join(' '));
    else trigger.removeAttribute('aria-describedby');
  };

  const commit = (control, value) => {
    const { input } = control;
    if (input.value === value) return;
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  };

  const enhance = (input) => {
    if (controls.has(input) || 'nativePicker' in input.dataset) return;
    const hadFocus = document.activeElement === input;
    const root = make('div', `dt-field${input.hasAttribute('data-picker-compact') ? ' is-compact' : ''}`);
    const trigger = make('button', 'dt-trigger', { 'aria-haspopup': 'dialog', 'aria-expanded': 'false' });
    const text = make('span', 'dt-value');
    const clear = make('button', 'dt-clear');
    const error = make('p', 'field-error dt-field-error', { id: `dt-message-${nextId++}` });
    error.hidden = true;
    trigger.append(icon(MODES[input.type].icon), text);
    clear.append(icon('fa-solid fa-xmark'));
    input.before(root);
    root.append(input, trigger, clear, error);
    input.tabIndex = -1;
    input.setAttribute('aria-hidden', 'true');

    const control = { input, root, trigger, text, clear, error };
    controls.set(input, control);
    // Setting input.value from a script fires no event, so watch the setter.
    Object.defineProperty(input, 'value', {
      configurable: true,
      get() { return nativeValue.get.call(this); },
      set(value) { nativeValue.set.call(this, value); sync(control); },
    });
    trigger.addEventListener('click', () => { if (picker?.control === control) close(); else open(control); });
    clear.addEventListener('click', () => { close(false); commit(control, ''); trigger.focus(); });
    // Labels, and scripts that focus the input, end up on the visible control.
    input.addEventListener('focus', () => trigger.focus());
    input.addEventListener('click', (event) => { event.preventDefault(); trigger.focus(); });
    input.addEventListener('change', () => sync(control));
    input.addEventListener('invalid', (event) => {
      event.preventDefault();
      error.textContent = input.validity.valueMissing ? MODES[input.type].missing : input.validationMessage;
      error.hidden = false;
      sync(control);
      if (input.form?.querySelector('input:invalid, select:invalid, textarea:invalid') === input) {
        window.setTimeout(() => trigger.focus());
      }
    });
    control.observer = new MutationObserver(() => sync(control));
    control.observer.observe(input, { attributes: true, attributeFilter: ['disabled', 'hidden', 'required', 'value', 'aria-label'] });
    sync(control);
    if (hadFocus) trigger.focus();
  };

  // ---- Page events ---------------------------------------------------------
  document.addEventListener('keydown', (event) => {
    if (!picker) return;
    if (event.key === 'Escape') {
      // Handled first, so a surrounding dialog stays open.
      event.preventDefault();
      event.stopPropagation();
      close();
      return;
    }
    if (event.key !== 'Tab') return;
    const stops = [...picker.card.querySelectorAll('button, input')]
      .filter((element) => element.tabIndex >= 0 && element.getClientRects().length);
    const index = stops.indexOf(document.activeElement);
    const next = event.shiftKey ? (index <= 0 ? stops.length - 1 : index - 1) : (index + 1) % stops.length;
    event.preventDefault();
    event.stopPropagation();
    stops[next].focus();
  }, true);
  document.addEventListener('pointerdown', (event) => {
    if (picker && !picker.host.contains(event.target) && !picker.control.root.contains(event.target)) close(false);
  }, true);
  document.addEventListener('close', (event) => { if (picker && event.target.contains(picker.host)) close(false); }, true);
  document.addEventListener('scroll', (event) => { if (picker && !picker.host.contains(event.target)) place(); }, true);
  window.addEventListener('resize', place);
  window.visualViewport?.addEventListener('scroll', place);
  window.visualViewport?.addEventListener('resize', () => {
    place();
    if (picker && sheet.matches && document.activeElement?.matches('.dt-number')) document.activeElement.scrollIntoView({ block: 'nearest' });
  });

  const syncAll = () => controls.forEach(sync);
  // Both run before the browser has finished restoring the old values.
  document.addEventListener('reset', () => window.setTimeout(syncAll));
  window.addEventListener('pageshow', () => window.setTimeout(syncAll));

  const start = () => {
    document.querySelectorAll(SELECTOR).forEach(enhance);
    new MutationObserver((records) => {
      records.forEach((record) => record.addedNodes.forEach((node) => {
        if (node.nodeType !== Node.ELEMENT_NODE) return;
        if (node.matches(SELECTOR)) enhance(node);
        else node.querySelectorAll(SELECTOR).forEach(enhance);
      }));
      // Forget controls whose dialog content was replaced.
      if (!records.some((record) => record.removedNodes.length)) return;
      controls.forEach((control, input) => {
        if (input.isConnected) return;
        if (picker?.members.includes(control)) close(false);
        control.observer.disconnect();
        controls.delete(input);
      });
    }).observe(document.body, { childList: true, subtree: true });
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
  else start();
})();
