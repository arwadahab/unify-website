(() => {
  const pad = (value) => String(value).padStart(2, '0');
  const parse = (value) => {
    const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value || '');
    return match ? new Date(+match[1], +match[2] - 1, +match[3], +match[4], +match[5]) : null;
  };
  const format = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  const label = (date) => date.toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) + ' · ' + date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  const monthLabel = (date) => date.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
  const init = (root = document) => root.querySelectorAll('input[type="datetime-local"]:not([data-picker-ready])').forEach((input) => {
    input.dataset.pickerReady = 'true'; input.required = false; input.setAttribute('aria-hidden', 'true'); input.tabIndex = -1;
    const wrapper = document.createElement('div'); wrapper.className = 'dt-picker';
    input.parentNode.insertBefore(wrapper, input); wrapper.append(input);
    input.classList.add('dt-native');
    const compact = input.hasAttribute('data-picker-compact');
    const trigger = document.createElement('button'); trigger.type = 'button'; trigger.className = 'dt-trigger'; trigger.setAttribute('aria-haspopup', 'dialog'); trigger.setAttribute('aria-expanded', 'false');
    if (!compact) trigger.textContent = '▦  Pick a date and time';
    const clear = document.createElement('button'); clear.type = 'button'; clear.className = 'dt-clear'; clear.setAttribute('aria-label', 'Clear date and time'); clear.textContent = '×';
    const panel = document.createElement('div'); panel.className = 'dt-panel'; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Choose date and time'); panel.hidden = true;
    wrapper.append(trigger, clear, panel);
    const error = wrapper.parentElement.querySelector('.field-error');
    if (wrapper.parentElement.classList.contains('has-error')) { trigger.setAttribute('aria-invalid', 'true'); if (error) { error.id ||= `${input.id}-error`; trigger.setAttribute('aria-describedby', error.id); } }
    let selected = parse(input.value); let view = selected || new Date(); let timeTouched = !!selected; let focusDate = selected || new Date();
    // ---- Time stepper: hour (1-12), minute (steps of 5), AM/PM ----
    // With no date chosen yet, the stepper shows the default time 11:59 PM.
    const currentTime = () => (selected ? { h: selected.getHours(), m: selected.getMinutes() } : { h: 23, m: 59 });
    const timeStepper = () => {
      const { h, m } = currentTime();
      const hour12 = h % 12 || 12;
      const isPM = h >= 12;
      const column = (part, value, name) => `<div class="dt-step">`
        + `<button type="button" data-step="${part}" data-dir="1" aria-label="Increase ${name}">▲</button>`
        + `<span class="dt-step-value" aria-label="${name} ${value}">${pad(value)}</span>`
        + `<button type="button" data-step="${part}" data-dir="-1" aria-label="Decrease ${name}">▼</button></div>`;
      return `<div class="dt-custom" role="group" aria-label="Time"><span class="dt-custom-label">Time</span>`
        + `<div class="dt-stepper">${column('hour', hour12, 'hour')}<span class="dt-colon" aria-hidden="true">:</span>${column('minute', m, 'minute')}`
        + `<div class="dt-ampm"><button type="button" data-ampm="AM" aria-pressed="${!isPM}">AM</button><button type="button" data-ampm="PM" aria-pressed="${isPM}">PM</button></div></div>`
        + `<span class="sr-only" aria-live="polite">${hour12}:${pad(m)} ${isPM ? 'PM' : 'AM'}</span></div>`;
    };
    // Move the hour or minute one step up (dir = 1) or down (dir = -1).
    const stepTime = (part, dir) => {
      let { h, m } = currentTime();
      if (part === 'hour') {
        // Stay in the same half of the day: 11 PM + 1 hour wraps to 12 PM.
        const isPM = h >= 12;
        const hour12 = ((h % 12 || 12) - 1 + dir + 12) % 12 + 1;
        h = (hour12 % 12) + (isPM ? 12 : 0);
      } else {
        // Snap to multiples of 5: 59 goes up to 00 and down to 55.
        m = dir > 0 ? (Math.floor(m / 5) + 1) * 5 % 60 : (Math.ceil(m / 5) - 1) * 5;
        if (m < 0) m = 55;
      }
      return { h, m };
    };
    const setAmPm = (period) => {
      let { h, m } = currentTime();
      if (period === 'AM' && h >= 12) h -= 12;
      if (period === 'PM' && h < 12) h += 12;
      return { h, m };
    };
    // Apply a new time to the selected day (today when no day is chosen yet).
    const setTime = ({ h, m }) => {
      const base = selected || new Date();
      selected = new Date(base.getFullYear(), base.getMonth(), base.getDate(), h, m);
      timeTouched = true; view = selected; sync(); build();
    };
    const sync = () => {
      const accessibleLabel = selected ? `Change due date and time, selected ${label(selected)}` : 'Pick due date and time';
      if (compact) {
        trigger.innerHTML = '<i class="fa-regular fa-calendar" aria-hidden="true"></i>';
        trigger.setAttribute('aria-label', accessibleLabel);
        trigger.title = accessibleLabel;
      } else {
        trigger.textContent = selected ? `▦  ${label(selected)}` : '▦  Pick a date and time';
      }
      clear.hidden = compact || !selected; input.value = selected ? format(selected) : ''; input.dispatchEvent(new Event('change', { bubbles: true }));
    };
    const build = () => {
      const month = view.getMonth(), year = view.getFullYear();
      const first = new Date(year, month, 1); const start = new Date(year, month, 1 - first.getDay());
      panel.innerHTML = `<div class="dt-heading"><button type="button" data-month="-1" aria-label="Previous month">‹</button><strong>${monthLabel(view)}</strong><button type="button" data-month="1" aria-label="Next month">›</button></div><div class="dt-week">${['S','M','T','W','T','F','S'].map((x) => `<span>${x}</span>`).join('')}</div><div class="dt-days">${Array.from({length:42},(_,i)=>{const d=new Date(start);d.setDate(start.getDate()+i);const key=`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;const today=new Date();const chosen=selected&&key===format(selected).slice(0,10);return `<button type="button" class="dt-day ${d.getMonth()!==month?'other':''} ${chosen?'selected':''} ${d.toDateString()===today.toDateString()?'today':''}" data-date="${key}" aria-label="${d.toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric',year:'numeric'})}" tabindex="${d.toDateString()===focusDate.toDateString()?'0':'-1'}">${d.getDate()}</button>`}).join('')}</div><div class="dt-quick"><button type="button" data-quick="0">Today</button><button type="button" data-quick="1">Tomorrow</button><button type="button" data-quick="7">Next week</button></div><div class="dt-times">${['09:00','12:00','15:00','18:00','23:59'].map(t=>`<button type="button" data-time="${t}">${new Date(`2000-01-01T${t}`).toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'})}</button>`).join('')}</div>${timeStepper()}<footer><button type="button" data-clear>Clear</button><button type="button" data-today>Today</button><button type="button" data-done>Done</button></footer>`;
    };
    const open = () => {
      view = selected || new Date(); build(); panel.hidden = false; trigger.setAttribute('aria-expanded','true');
      if (compact) {
        if (window.scrollX) window.scrollTo(0, window.scrollY);
        const bounds = wrapper.getBoundingClientRect();
        const panelHeight = panel.getBoundingClientRect().height;
        if (window.innerHeight - bounds.bottom < panelHeight + 8 && bounds.top > panelHeight + 8) {
          panel.style.top = 'auto';
          panel.style.bottom = 'calc(100% + 6px)';
        } else {
          panel.style.top = 'calc(100% + 6px)';
          panel.style.bottom = 'auto';
        }
      } else {
        panel.style.top = 'calc(100% + 6px)';
        panel.style.bottom = 'auto';
        panel.scrollIntoView({ block: 'nearest' });
      }
      panel.querySelector('.dt-day[tabindex="0"]')?.focus({ preventScroll: true });
    };
    const close = () => { panel.hidden = true; trigger.setAttribute('aria-expanded','false'); trigger.focus(); };
    trigger.addEventListener('click', () => panel.hidden ? open() : close()); clear.addEventListener('click', () => { selected=null; timeTouched=false; sync(); });
    panel.addEventListener('click', (event) => {
      const b=event.target.closest('button'); if(!b)return;
      if(b.dataset.month){view=new Date(view.getFullYear(),view.getMonth()+Number(b.dataset.month),1);build();}
      else if(b.dataset.date){const [y,m,d]=b.dataset.date.split('-').map(Number); const base=selected||new Date(y,m-1,d,23,59); selected=new Date(y,m-1,d,timeTouched?base.getHours():23,timeTouched?base.getMinutes():59);view=selected;sync();build();}
      else if(b.dataset.quick!==undefined){const d=new Date();d.setDate(d.getDate()+Number(b.dataset.quick));selected=new Date(d.getFullYear(),d.getMonth(),d.getDate(),23,59);timeTouched=false;view=selected;sync();build();}
      else if(b.dataset.time){const [h,m]=b.dataset.time.split(':').map(Number);const base=selected||new Date();selected=new Date(base.getFullYear(),base.getMonth(),base.getDate(),h,m);timeTouched=true;sync();build();refocus(`[data-time="${b.dataset.time}"]`);}
      else if(b.dataset.clear!==undefined){selected=null;timeTouched=false;sync();build();}
      else if(b.dataset.today!==undefined){const d=new Date();selected=new Date(d.getFullYear(),d.getMonth(),d.getDate(),timeTouched&&selected?selected.getHours():23,timeTouched&&selected?selected.getMinutes():59);timeTouched=!!selected;view=selected;sync();build();}
      else if(b.dataset.step){setTime(stepTime(b.dataset.step, Number(b.dataset.dir)));refocus(`[data-step="${b.dataset.step}"][data-dir="${b.dataset.dir}"]`);}
      else if(b.dataset.ampm){setTime(setAmPm(b.dataset.ampm));refocus(`[data-ampm="${b.dataset.ampm}"]`);}
      else if(b.dataset.done!==undefined)close();
    });
    // build() redraws the panel, so put keyboard focus back on the same button.
    const refocus = (selector) => panel.querySelector(selector)?.focus();
    panel.addEventListener('keydown',(event)=>{const day=event.target.closest('.dt-day');if(!day)return;let d=parse(`${day.dataset.date}T12:00`);if(event.key==='ArrowLeft')d.setDate(d.getDate()-1);else if(event.key==='ArrowRight')d.setDate(d.getDate()+1);else if(event.key==='ArrowUp')d.setDate(d.getDate()-7);else if(event.key==='ArrowDown')d.setDate(d.getDate()+7);else if(event.key==='PageUp')view=new Date(view.getFullYear(),view.getMonth()-1,1);else if(event.key==='PageDown')view=new Date(view.getFullYear(),view.getMonth()+1,1);else if(event.key==='Escape'){event.preventDefault();close();return;}else if(event.key==='Enter'||event.key===' '){event.preventDefault();day.click();return;}else return;event.preventDefault();focusDate=d;view=new Date(d.getFullYear(),d.getMonth(),1);build();panel.querySelector(`.dt-day[aria-label="${d.toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric',year:'numeric'})}"]`)?.focus();});
    document.addEventListener('pointerdown',(event)=>{if(!wrapper.contains(event.target)&&!panel.hidden)close();}); sync();
  });
  window.initDateTimePickers = init;
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',()=>init());else init();
})();
