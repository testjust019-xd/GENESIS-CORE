/* GENESIS Studio — first-run assistant. Same questions and install job as the terminal app. */
(() => {
'use strict';

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' }, ...opts,
    body: opts.body && typeof opts.body !== 'string' ? JSON.stringify(opts.body) : opts.body,
  });
  let data = null;
  try { data = await res.json(); } catch { /* empty */ }
  if (!res.ok) throw new Error((data && typeof data.detail === 'string') ? data.detail : `Request failed (${res.status})`);
  return data;
}

const STEPS = ['Welcome', 'Discovery', 'Autonomy', 'Plugins', 'Model', 'Install'];
let host = null, info = null, step = 0, poll = null, tipText = '', tipAt = 0;
const answers = { name: '', heard_from: null, autonomy: 'careful', model: null, with_search: true, skipModel: false };

function close() {
  clearInterval(poll); poll = null;
  if (host) host.remove();
  host = null;
  document.body.classList.remove('setup-open');
  if (location.hash === '#setup') history.replaceState(null, '', location.pathname);
}

function shell(title, lead, body, actions) {
  host.replaceChildren(
    h('div', { class: 'setup-card', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'setup-title' },
      h('ol', { class: 'setup-steps', 'aria-label': 'Progress' },
        STEPS.map((label, i) => h('li', { class: i === step ? 'on' : i < step ? 'done' : '', 'aria-current': i === step ? 'step' : null, text: label }))),
      h('h2', { id: 'setup-title', text: title }),
      lead ? h('p', { class: 'setup-lead', text: lead }) : null,
      h('div', { class: 'setup-body' }, body),
      h('div', { class: 'setup-actions' }, actions)));
  const first = host.querySelector('input, .setup-opt, button.primary');
  if (first) first.focus({ preventScroll: true });
}

const next = (label, onClick, disabled) => h('button', { class: 'primary', text: label, onclick: onClick, disabled });
const back = () => h('button', { class: 'ghost', text: 'Back', onclick: () => { step -= 1; draw(); } });

function option(group, key, label, text, selected, onPick, disabled) {
  return h('button', {
    type: 'button', class: 'setup-opt' + (selected ? ' sel' : ''), role: 'radio', 'aria-checked': String(!!selected),
    disabled, onclick: () => onPick(key),
  }, h('b', { text: label }), text ? h('small', { text }) : null);
}

function stepWelcome() {
  const input = h('input', { type: 'text', id: 'setup-name', maxlength: '40', autocomplete: 'given-name', value: answers.name, placeholder: 'Your name' });
  input.addEventListener('input', () => { answers.name = input.value; });
  input.addEventListener('keydown', e => { if (e.key === 'Enter') { step = 1; draw(); } });
  shell('Welcome to GENESIS', 'It runs on your machine and keeps what it learns there. A few questions, then we set it up.',
    [h('label', { for: 'setup-name', text: 'What should GENESIS call you?' }), input],
    [h('button', { class: 'ghost', text: 'Skip for now', onclick: skip }), next('Continue', () => { step = 1; draw(); })]);
}

function stepHeard() {
  const grid = h('div', { class: 'setup-grid', role: 'radiogroup', 'aria-label': 'How did you hear about GENESIS' },
    info.heard_from.map(o => option('heard', o.key, o.label, '', answers.heard_from === o.key, key => { answers.heard_from = key; draw(); })));
  shell('How did you hear about GENESIS?', 'Optional. It only helps the project know where to share it.', grid,
    [back(), next(answers.heard_from ? 'Continue' : 'Skip', () => { step = 2; draw(); })]);
}

function stepAutonomy() {
  const list = h('div', { class: 'setup-list', role: 'radiogroup', 'aria-label': 'Autonomy level' },
    info.autonomy.map(o => option('autonomy', o.key, o.label, o.text, answers.autonomy === o.key, key => { answers.autonomy = key; draw(); })));
  shell('How much freedom should GENESIS have?', 'You can change this later. Every action stays visible.', list,
    [back(), next('Continue', () => { step = 3; draw(); })]);
}

function stepPlugins() {
  const list = h('div', { class: 'setup-list' },
    info.plugins.map(p => h('div', { class: 'setup-opt off', 'aria-disabled': 'true' },
      h('b', {}, p.label, h('span', { class: 'soon', text: 'Soon' })), h('small', { text: p.text }))));
  shell('Plugins', 'Not available yet. We are making the core solid first.', list,
    [back(), next('Continue', saveProfile)]);
}

async function saveProfile() {
  try {
    await api('/api/setup/profile', { method: 'POST', body: { name: answers.name, heard_from: answers.heard_from, autonomy: answers.autonomy } });
    step = 4; draw();
  } catch (e) { error(e.message); }
}

function error(message) {
  const old = host.querySelector('.setup-error');
  if (old) old.remove();
  host.querySelector('.setup-actions').before(h('p', { class: 'setup-error', role: 'alert', text: message }));
}

function badge(m) {
  if (m.installed) return h('span', { class: 'tag ok', text: 'Installed' });
  if (m.recommended) return h('span', { class: 'tag rec', text: 'Recommended' });
  if (m.fit === 'heavy') return h('span', { class: 'tag warn', text: 'Heavy for this device' });
  return null;
}

function stepModel() {
  if (!answers.model && !answers.skipModel) {
    const rec = info.models.find(m => m.recommended) || info.models[0];
    answers.model = rec.key;
  }
  const list = h('div', { class: 'setup-list', role: 'radiogroup', 'aria-label': 'Model' },
    info.models.map(m => h('button', {
      type: 'button', class: 'setup-opt' + (answers.model === m.key && !answers.skipModel ? ' sel' : ''), role: 'radio',
      'aria-checked': String(answers.model === m.key && !answers.skipModel),
      onclick: () => { answers.model = m.key; answers.skipModel = false; draw(); },
    }, h('b', {}, m.title, badge(m)), h('small', { text: `${m.size_gb} GB download · needs about ${m.min_ram_gb} GB of memory · ${m.note}` }))));
  const skip = h('button', {
    type: 'button', class: 'setup-opt' + (answers.skipModel ? ' sel' : ''), role: 'radio', 'aria-checked': String(answers.skipModel),
    onclick: () => { answers.skipModel = true; draw(); },
  }, h('b', { text: 'I already have a model' }), h('small', { text: 'Use Ollama or LM Studio. Nothing is downloaded.' }));
  const search = h('label', { class: 'setup-check' },
    h('input', { type: 'checkbox', checked: answers.with_search, onchange: e => { answers.with_search = e.target.checked; } }),
    ' Also set up private web search (needs Docker; skipped if unavailable)');
  const mem = info.memory_gb ? `This device has about ${info.memory_gb} GB of memory.` : 'Pick a model one click will download.';
  shell('Choose a model', mem, [list, skip, search], [back(), next('Install', startInstall)]);
}

async function startInstall() {
  try {
    await api('/api/setup/install', { method: 'POST', body: { model: answers.skipModel ? null : answers.model, with_search: answers.with_search } });
    step = 5; drawInstall(null);
    poll = setInterval(refresh, 1000); refresh();
  } catch (e) { error(e.message); }
}

function bar(s) {
  const pct = s.total ? Math.min(100, Math.round(s.done / s.total * 100)) : 0;
  return h('div', { class: 'pbar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(pct) },
    h('i', { style: `width:${s.status === 'running' && !s.total ? 8 : pct}%` }));
}

const MARK = { waiting: '·', running: '…', done: '✓', skipped: '–', failed: '✕' };

function drawInstall(st) {
  const steps = st ? st.steps : [];
  const finished = st && st.finished;
  const rows = steps.map(s => h('li', { class: 'inst ' + s.status },
    h('span', { class: 'mk', 'aria-hidden': 'true', text: MARK[s.status] || '·' }),
    h('div', {}, h('b', { text: s.label }), h('small', { text: s.status === 'running' ? 'Working…' : (s.detail || s.status) }),
      s.status === 'running' ? bar(s) : null)));
  if (st && st.tip && (!tipText || Date.now() - tipAt > 7000)) { tipText = st.tip; tipAt = Date.now(); }
  const tip = tipText && !(st && st.finished) ? h('p', { class: 'setup-tip', text: 'Tip: ' + tipText }) : null;
  const failed = finished && st.failed.length;
  const actions = finished
    ? [next(failed ? 'Continue anyway' : 'Open Studio', () => { close(); location.reload(); })]
    : [h('button', { class: 'ghost', text: 'Cancel install', onclick: () => api('/api/setup/install/cancel', { method: 'POST' }).catch(() => {}) }),
       h('button', { class: 'ghost', text: 'Continue in background', onclick: close })];
  shell(finished ? (failed ? 'Almost there' : 'GENESIS is ready') : 'Installing', finished ? (failed ? 'Some steps failed. GENESIS still works, and you can retry from the terminal with genesis provision.' : 'Everything is installed.') : 'You can keep this window open. Large models take a few minutes.',
    [h('ul', { class: 'setup-installs', 'aria-live': 'polite' }, rows), tip], actions);
}

async function refresh() {
  try {
    const st = await api('/api/setup/install/status');
    drawInstall(st);
    if (st.finished) { clearInterval(poll); poll = null; }
  } catch { /* keep polling */ }
}

async function skip() {
  try { await api('/api/setup/profile', { method: 'POST', body: { name: answers.name, heard_from: null, autonomy: 'careful' } }); } catch { /* ignore */ }
  close();
}

function draw() { [stepWelcome, stepHeard, stepAutonomy, stepPlugins, stepModel][step](); }

async function open(force) {
  try { info = await api('/api/setup/state'); } catch { return; }
  if (!info.needed && !force) return;
  const p = info.profile || {};
  if (p.name) answers.name = p.name;
  if (p.autonomy) answers.autonomy = p.autonomy;
  step = 0;
  host = h('div', { class: 'setup', id: 'setup' });
  document.body.append(host);
  document.body.classList.add('setup-open');
  host.addEventListener('keydown', e => { if (e.key === 'Escape' && step < 5) skip(); });
  draw();
}

window.genesisSetup = { open: () => open(true) };
if (location.hash === '#setup') open(true); else open(false);
})();
