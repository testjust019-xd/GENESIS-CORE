/* GENESIS Studio — dependency-free, DOM-built (no innerHTML with user content). */
(() => {
'use strict';

// ---------- helpers ----------
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const NS = 'http://www.w3.org/2000/svg';

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'dataset') Object.assign(el.dataset, v);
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
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const detail = data && data.detail;
    throw new Error(typeof detail === 'string' ? detail : (Array.isArray(detail) ? detail.map(d => d.msg).join('; ') : `Request failed (${res.status})`));
  }
  return data;
}

function toast(message, kind = '') {
  const t = h('div', { class: 'toast ' + kind, text: message });
  $('#toasts').append(t);
  setTimeout(() => t.remove(), 4200);
}

function ago(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (isNaN(s)) return '';
  if (s < 60) return 'just now';
  if (s < 3600) return Math.floor(s / 60) + ' min ago';
  if (s < 86400) return Math.floor(s / 3600) + ' h ago';
  return Math.floor(s / 86400) + ' d ago';
}

const store = (() => {
  try { localStorage.setItem('_t', '1'); localStorage.removeItem('_t'); return localStorage; }
  catch { return { getItem: () => null, setItem: () => {} }; }
})();

// ---------- the orb ----------
function orbSVG() {
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 120 120');
  svg.setAttribute('class', 'orb');
  svg.setAttribute('aria-hidden', 'true');
  svg.innerHTML = `
    <circle class="halo" cx="60" cy="60" r="56"/>
    <circle class="shell-fill" cx="60" cy="60" r="44"/>
    <circle class="spin" cx="60" cy="60" r="51"/>
    <g class="eyes-open"><ellipse class="face" cx="46" cy="52" rx="6" ry="8"/><ellipse class="face" cx="74" cy="52" rx="6" ry="8"/></g>
    <g class="eyes-happy"><path class="face" d="M39 55q7-10 14 0"/><path class="face" d="M67 55q7-10 14 0"/></g>
    <g class="eyes-x"><path class="face" d="M40 46l12 12M52 46L40 58M68 46l12 12M80 46L68 58"/></g>
    <path class="face m-flat" d="M53 73h14l-7 9z"/>
    <path class="face m-smile" d="M47 72q13 14 26 0"/>
    <circle class="face m-o" cx="60" cy="77" r="5"/>
    <path class="face m-wave" d="M46 77q4-7 8 0t8 0t8 0"/>`;
  return svg;
}
const root = document.documentElement;
let orbTimer = null;
function setOrb(state, revertMs = 0) {
  clearTimeout(orbTimer);
  root.dataset.state = state;
  if (revertMs) orbTimer = setTimeout(() => setOrb(restingState()), revertMs);
}
function restingState() { return app.approvals.length ? 'alert' : 'idle'; }

// ---------- app state ----------
const app = {
  view: 'chat', sessions: [], activeId: null, busy: false, approvals: [], status: null,
  inspector: false, turnTools: [],
};

// ---------- tiny markdown renderer (safe: builds nodes) ----------
function inline(text) {
  const out = [];
  const re = /(`[^`\n]+`|\*\*[^*\n]+\*\*)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    out.push(tok[0] === '`' ? h('code', { text: tok.slice(1, -1) }) : h('strong', { text: tok.slice(2, -2) }));
    last = m.index + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function renderMarkdown(text) {
  const frag = document.createDocumentFragment();
  const lines = text.split('\n');
  let i = 0, para = [];
  const flush = () => { if (para.length) { frag.append(h('p', {}, inline(para.join(' ')))); para = []; } };
  while (i < lines.length) {
    const line = lines[i];
    const fence = line.match(/^\s*```(\w*)/);
    if (fence) {
      flush();
      const code = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
      i++;
      const lang = fence[1] || 'code';
      const body = code.join('\n');
      const copy = h('button', { type: 'button', 'aria-label': 'Copy code', text: 'Copy', onclick: async () => {
        try { await navigator.clipboard.writeText(body); copy.textContent = 'Copied'; setTimeout(() => (copy.textContent = 'Copy'), 1400); }
        catch { toast('Copy is not available here', 'bad'); }
      } });
      frag.append(h('pre', {}, h('div', { class: 'bar' }, h('span', { text: lang }), copy), h('code', { text: body })));
      continue;
    }
    const head = line.match(/^(#{1,4})\s+(.*)/);
    if (head) { flush(); frag.append(h(head[1].length <= 2 ? 'h3' : 'h4', {}, inline(head[2]))); i++; continue; }
    if (/^\s*[-*]\s+/.test(line) || /^\s*\d+\.\s+/.test(line)) {
      flush();
      const ordered = /^\s*\d+\./.test(line);
      const list = h(ordered ? 'ol' : 'ul');
      while (i < lines.length && (/^\s*[-*]\s+/.test(lines[i]) || /^\s*\d+\.\s+/.test(lines[i]))) {
        list.append(h('li', {}, inline(lines[i].replace(/^\s*(?:[-*]|\d+\.)\s+/, ''))));
        i++;
      }
      frag.append(list);
      continue;
    }
    if (!line.trim()) { flush(); i++; continue; }
    para.push(line.trim());
    i++;
  }
  flush();
  return frag;
}

// ---------- navigation ----------
const VIEWS = {
  chat: { title: null, load: () => {} },
  missions: { title: 'Missions', load: renderMissions },
  memory: { title: 'Memory', load: renderMemory },
  files: { title: 'Files', load: renderFiles },
  explorer: { title: 'Explorer', load: renderExplorer },
  library: { title: 'Library', load: renderLibrary },
  skills: { title: 'Skills', load: renderSkills },
  artifacts: { title: 'Artifacts', load: renderArtifacts },
  learn: { title: 'Learn', load: renderLearn },
  evolution: { title: 'Evolution', load: renderEvolution },
  system: { title: 'System', load: renderSystem },
};

function go(view) {
  if (!VIEWS[view]) return;
  app.view = view;
  for (const v of Object.keys(VIEWS)) $('#view-' + v).hidden = v !== view;
  for (const b of $$('.rail-btn[data-view]')) {
    if (b.dataset.view === view) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  }
  $('#dock').hidden = view !== 'chat';
  if (view !== 'chat') $('#title').textContent = VIEWS[view].title;
  else updateHeader();
  $('#subtitle').textContent = view === 'chat' ? subtitleText() : 'GENESIS Studio';
  if (view !== 'chat') $('#view-' + view).scrollTop = 0;
  VIEWS[view].load();
  if (view === 'chat') $('#input').focus({ preventScroll: true });
  history.replaceState(null, '', '#' + view);
}

function updateHeader() {
  if (app.view && app.view !== 'chat') return;
  const s = app.sessions.find(x => x.id === app.activeId);
  $('#title').textContent = s ? s.title : 'New conversation';
}
function subtitleText() {
  if (app.view && app.view !== 'chat') return 'GENESIS Studio';
  const s = app.sessions.find(x => x.id === app.activeId);
  return s ? 'Updated ' + ago(s.updated_at) : 'Not started yet';
}

// ---------- chat ----------
const STARTERS = [
  'Explain what you can do on this device',
  'Help me plan a small project',
  'Summarize what you remember about me',
];

async function loadSessions() {
  try { app.sessions = (await api('/api/sessions')).sessions; } catch (e) { toast(e.message, 'bad'); }
  updateHeader();
}

async function openSession(id) {
  app.activeId = id;
  const { messages } = await api(`/api/sessions/${id}/messages`);
  const thread = $('#thread');
  thread.replaceChildren();
  for (const m of messages) if (m.role === 'user' || m.role === 'assistant') thread.append(turnEl(m.role, m.content));
  showThread(messages.length > 0);
  updateHeader();
  $('#subtitle').textContent = subtitleText();
  scrollDown(true);
}

function newConversation() {
  app.activeId = null;
  $('#thread').replaceChildren();
  showThread(false);
  go('chat');
  updateHeader();
  $('#input').focus();
}

function showThread(on) {
  $('#hero').hidden = on;
  $('#thread').hidden = !on;
}

function turnEl(role, text) {
  const me = role === 'user';
  const bubble = h('div', { class: 'bubble' });
  if (me) bubble.textContent = text; else bubble.append(renderMarkdown(text));
  const who = me ? null : h('div', { class: 'who' }, miniOrb(), 'GENESIS');
  return h('div', { class: 'turn ' + (me ? 'me' : 'ai') }, who, bubble);
}
function miniOrb() { const w = h('span', { class: 'orb-wrap' }); w.append(orbSVG()); w.firstChild.style.cssText = 'width:22px;height:22px'; return w; }

function scrollDown(force) {
  const v = $('#view-chat');
  if (force || v.scrollHeight - v.scrollTop - v.clientHeight < 160) v.scrollTop = v.scrollHeight;
}

function toolChip(ev) {
  const status = ev.status || ev.type || '';
  const cls = /ok|completed|success/.test(status) ? 'ok' : /deni|fail|error|block/.test(status) ? 'bad' : /pending|approval/.test(status) ? 'wait' : '';
  const glyph = cls === 'ok' ? '✔' : cls === 'bad' ? '✖' : cls === 'wait' ? '?' : '•';
  return h('span', { class: 'tool ' + cls, title: status }, `${glyph} ${ev.tool || ev.type}`);
}

async function send(text) {
  if (app.busy || !text.trim()) return;
  app.busy = true;
  $('#send').disabled = true;
  if (!app.activeId) {
    const { session } = await api('/api/sessions', { method: 'POST', body: { title: 'New conversation' } });
    app.activeId = session.id;
    app.sessions.unshift(session);
  }
  showThread(true);
  const thread = $('#thread');
  thread.append(turnEl('user', text));
  const bubble = h('div', { class: 'bubble' });
  const typing = h('div', { class: 'typing', 'aria-label': 'GENESIS is thinking' }, h('i'), h('i'), h('i'));
  const aiTurn = h('div', { class: 'turn ai' }, h('div', { class: 'who' }, miniOrb(), 'GENESIS'), typing);
  thread.append(aiTurn);
  scrollDown(true);
  app.turnTools = [];
  renderTurnTools();
  setOrb('thinking');

  let acc = '', toolsRow = null, rafPending = false, finalState = 'happy';
  const paint = () => {
    rafPending = false;
    bubble.replaceChildren(renderMarkdown(acc));
    scrollDown(false);
  };
  const addTool = ev => {
    if (!toolsRow) { toolsRow = h('div', { class: 'tools' }); aiTurn.append(toolsRow); }
    toolsRow.append(toolChip(ev));
    app.turnTools.push(ev);
    renderTurnTools();
  };

  try {
    const res = await fetch(`/api/sessions/${app.activeId}/messages/stream`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content: text }),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Request failed (${res.status})`);
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
        if (!chunk.startsWith('data: ')) continue;
        const ev = JSON.parse(chunk.slice(6));
        if (ev.type === 'delta') {
          if (typing.isConnected) { typing.replaceWith(bubble); setOrb('working'); }
          acc += ev.content;
          if (!rafPending) { rafPending = true; requestAnimationFrame(paint); }
        } else if (ev.type === 'activity') {
          addTool(ev.event);
        } else if (ev.type === 'approval') {
          const a = ev.approval;
          const card = approvalCard({ id: a.id, tool_name: a.tool, reason: a.reason, arguments: a.arguments }, () => { card.remove(); setOrb('working'); });
          card.classList.add('inline');
          aiTurn.append(h('div', { class: 'ask' }, h('p', { text: 'GENESIS wants to run a tool and is waiting for you.' }), card));
          setOrb('alert'); scrollDown(true); openInspector(false);
        } else if (ev.type === 'done') {
          if (typing.isConnected) typing.replaceWith(bubble);
          acc = (ev.assistant_message && ev.assistant_message.content) || acc;
          paint();
          const known = new Set(app.turnTools.map(t => (t.tool || '') + (t.status || '')));
          for (const a of ev.activity || []) if (a.type === 'tool' && !known.has((a.tool || '') + (a.status || ''))) addTool(a);
          $$('.ask', aiTurn).forEach(n => n.remove());
          const needs = (ev.activity || []).some(a => /approval/.test(a.status || ''));
          if (needs) {
            aiTurn.append(h('div', { class: 'notice' }, h('p', { text: 'GENESIS needs your approval to continue.' }),
              h('small', { text: 'Approve it in the activity panel, then ask again.' })));
            finalState = 'alert';
            await refreshApprovals();
            openInspector(true);
          }
          aiTurn.append(h('div', { class: 'who', style: 'padding-inline-start:30px;font-size:12px' }, `${ev.provider}/${ev.model}`));
        } else if (ev.type === 'error') {
          throw new Error(ev.detail);
        }
      }
    }
  } catch (e) {
    typing.remove();
    aiTurn.append(h('div', { class: 'notice err' }, h('p', { text: 'GENESIS could not answer.' }), h('small', { text: String(e.message || e) })));
    finalState = 'error';
  } finally {
    app.busy = false;
    $('#send').disabled = !$('#input').value.trim();
    if (!bubble.isConnected && !aiTurn.querySelector('.notice')) aiTurn.append(bubble);
    setOrb(finalState, finalState === 'alert' ? 0 : 3200);
    loadSessions().then(() => { $('#subtitle').textContent = subtitleText(); });
    scrollDown(false);
  }
}

// ---------- composer + slash commands ----------
const COMMANDS = [
  { cmd: '/new', desc: 'Start a new conversation', run: () => newConversation() },
  { cmd: '/missions', desc: 'Open missions', run: () => go('missions') },
  { cmd: '/memory', desc: 'Open memory', run: () => go('memory') },
  { cmd: '/library', desc: 'Documents and web research', run: () => go('library') },
  { cmd: '/skills', desc: 'Open skills', run: () => go('skills') },
  { cmd: '/learn', desc: 'Courses and lessons', run: () => go('learn') },
  { cmd: '/evolution', desc: 'See how GENESIS is progressing', run: () => go('evolution') },
  { cmd: '/system', desc: 'Models, hardware and approvals', run: () => go('system') },
  { cmd: '/theme', desc: 'Switch light or dark', run: () => toggleTheme() },
];
let slashIndex = 0;
function slashMatches() {
  const v = $('#input').value;
  if (!v.startsWith('/') || v.includes(' ')) return [];
  return COMMANDS.filter(c => c.cmd.startsWith(v.toLowerCase()));
}
function renderSlash() {
  const menu = $('#slash-menu'), items = slashMatches();
  menu.hidden = !items.length;
  menu.replaceChildren();
  slashIndex = Math.min(slashIndex, Math.max(0, items.length - 1));
  items.forEach((c, i) => menu.append(h('button', {
    type: 'button', role: 'option', 'aria-selected': String(i === slashIndex),
    onmousedown: e => { e.preventDefault(); runSlash(c); },
  }, h('b', { text: c.cmd }), h('span', { text: c.desc }))));
}
function runSlash(c) { $('#input').value = ''; autosize(); renderSlash(); c.run(); }
function autosize() {
  const t = $('#input');
  t.style.height = 'auto';
  t.style.height = Math.min(t.scrollHeight, 180) + 'px';
  $('#send').disabled = app.busy || !t.value.trim();
}

function initComposer() {
  const input = $('#input');
  input.addEventListener('input', () => { slashIndex = 0; autosize(); renderSlash(); });
  input.addEventListener('keydown', e => {
    const items = slashMatches();
    if (items.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); slashIndex = (slashIndex + 1) % items.length; renderSlash(); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); slashIndex = (slashIndex - 1 + items.length) % items.length; renderSlash(); return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); runSlash(items[slashIndex]); return; }
      if (e.key === 'Escape') { input.value = ''; autosize(); renderSlash(); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
  });
  $('#send').addEventListener('click', submit);
  const starters = $('#starters');
  for (const s of STARTERS) starters.append(h('button', { class: 'starter', type: 'button', text: s, onclick: () => send(s) }));
}
function submit() {
  const input = $('#input'), text = input.value.trim();
  if (!text) return;
  input.value = '';
  autosize();
  send(text);
}

// ---------- overlays: palette + conversations ----------
function openSheet(build) {
  const overlay = $('#overlay'), sheet = $('#sheet');
  sheet.replaceChildren();
  build(sheet);
  overlay.hidden = false;
  const first = $('input', sheet);
  if (first) first.focus();
}
function closeSheet() { $('#overlay').hidden = true; }

function listSheet(label, groups, placeholder) {
  openSheet(sheet => {
    sheet.setAttribute('aria-label', label);
    const input = h('input', { type: 'text', placeholder, 'aria-label': placeholder, autocomplete: 'off' });
    const list = h('div', { class: 'list', role: 'listbox' });
    let flat = [], sel = 0;
    const draw = () => {
      const q = input.value.trim().toLowerCase();
      list.replaceChildren(); flat = [];
      for (const g of groups()) {
        const items = g.items.filter(i => !q || i.label.toLowerCase().includes(q) || (i.hint || '').toLowerCase().includes(q));
        if (!items.length) continue;
        if (g.title) list.append(h('div', { class: 'group', text: g.title }));
        for (const it of items) {
          const idx = flat.push(it) - 1;
          list.append(h('button', { class: 'item', type: 'button', role: 'option', 'aria-selected': String(idx === sel), onclick: () => { closeSheet(); it.run(); } },
            h('span', { text: it.label }), it.hint ? h('small', { text: it.hint }) : null));
        }
      }
      if (!flat.length) list.append(h('div', { class: 'empty', text: 'Nothing matches.' }));
    };
    input.addEventListener('input', () => { sel = 0; draw(); });
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { e.preventDefault(); sel = Math.min(sel + 1, flat.length - 1); draw(); $('[aria-selected=true]', list)?.scrollIntoView({ block: 'nearest' }); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); sel = Math.max(sel - 1, 0); draw(); $('[aria-selected=true]', list)?.scrollIntoView({ block: 'nearest' }); }
      else if (e.key === 'Enter' && flat[sel]) { e.preventDefault(); closeSheet(); flat[sel].run(); }
    });
    sheet.append(input, list);
    draw();
  });
}

function openPalette() {
  listSheet('Command palette', () => [
    { title: 'Go to', items: [
      { label: 'Chat', run: () => go('chat') }, { label: 'Missions', run: () => go('missions') },
      { label: 'Memory', run: () => go('memory') }, { label: 'Library', hint: 'Documents and research', run: () => go('library') },
      { label: 'Skills', run: () => go('skills') }, { label: 'Learn', run: () => go('learn') },
      { label: 'Evolution', run: () => go('evolution') }, { label: 'System', run: () => go('system') },
    ] },
    { title: 'Do', items: [
      { label: 'New conversation', run: newConversation },
      { label: 'Switch conversation', run: openConversations },
      { label: 'Toggle activity panel', run: () => openInspector() },
      { label: 'Switch light or dark theme', run: toggleTheme },
    ] },
  ], 'Search commands');
}

function openConversations() {
  listSheet('Conversations', () => [{ title: 'Conversations', items: [
    { label: '＋ New conversation', run: newConversation },
    ...app.sessions.map(s => ({ label: s.title, hint: ago(s.updated_at), run: () => { go('chat'); openSession(s.id); } })),
  ] }], 'Find a conversation');
}

// ---------- inspector + approvals ----------
function openInspector(force) {
  app.inspector = force === true ? true : !app.inspector;
  $('#inspector').hidden = !app.inspector;
  $('#shell').classList.toggle('inspecting', app.inspector);
  $('#inspector-btn').setAttribute('aria-pressed', String(app.inspector));
  if (app.inspector) refreshApprovals();
}

function renderTurnTools() {
  const box = $('#insp-tools');
  box.replaceChildren(...app.turnTools.map(toolChip));
  $('#insp-empty').hidden = app.turnTools.length > 0;
}

function parseArgs(raw) { try { return JSON.stringify(typeof raw === 'string' ? JSON.parse(raw) : raw, null, 2); } catch { return String(raw); } }


// Shows the exact change for file-writing tools; other tools show their arguments.
function diffBox(a) {
  let args = null;
  try { args = typeof a.arguments === 'string' ? JSON.parse(a.arguments) : a.arguments; } catch { args = null; }
  const raw = h('code', { text: parseArgs(a.arguments) });
  if (!args || typeof args.path !== 'string' || typeof args.content !== 'string') return raw;
  const box = h('div', { class: 'diff-wrap' }, h('small', { class: 'sub', style: 'color:var(--dusk)', text: 'Checking the change…' }));
  api('/api/workspace/diff', { method: 'POST', body: { path: args.path, content: args.content } }).then(d => {
    box.replaceChildren(
      h('div', { class: 'diff-head' }, h('b', { text: d.path }), h('span', { class: 'tag ' + (d.is_new ? 'ok' : ''), text: d.is_new ? 'New file' : 'Modified' })),
      d.unchanged ? h('p', { class: 'sub', style: 'color:var(--dusk);margin:6px 0 0', text: 'No changes: the file already has this content.' })
        : h('pre', { class: 'diff' }, d.lines.map(l => h('span', { class: 'dl ' + l.kind, text: l.text + '\n' }))));
  }).catch(() => box.replaceChildren(raw));
  return box;
}

function approvalCard(a, onDone) {
  const decide = async decision => {
    try {
      const r = await api(`/api/approvals/${a.id}`, { method: 'POST', body: { decision } });
      toast(decision === 'approve' ? (r.inline ? 'Approved' : 'Approved. Ask again to run it.') : 'Rejected', decision === 'approve' ? 'good' : '');
      await refreshApprovals();
      onDone && onDone();
    } catch (e) { toast(e.message, 'bad'); }
  };
  return h('div', { class: 'appr' },
    h('strong', { text: a.tool_name }), a.reason ? h('div', { class: 'sub', style: 'color:var(--dusk);font-size:13px', text: a.reason }) : null,
    diffBox(a),
    h('div', { class: 'acts' },
      h('button', { class: 'btn primary', type: 'button', text: 'Approve', onclick: () => decide('approve') }),
      h('button', { class: 'btn danger', type: 'button', text: 'Reject', onclick: () => decide('reject') })));
}

async function refreshApprovals() {
  try { app.approvals = (await api('/api/approvals')).approvals; } catch { return; }
  const n = app.approvals.length;
  const badge = $('#appr-badge');
  badge.hidden = n === 0; badge.textContent = n;
  const box = $('#insp-approvals');
  box.replaceChildren(...(n ? app.approvals.map(a => approvalCard(a)) : [h('p', { style: 'color:var(--dusk);font-size:14px;margin:0', text: 'Nothing is waiting for approval.' })]));
  if (!app.busy) setOrb(restingState());
  if (app.view === 'system') renderSystem();
}


// ---------- files ----------
const fileState = { path: '', open: null };

function fmtSize(n) { return n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB'; }

async function renderFiles() {
  const box = $('#view-files');
  const page = pageShell('Files', 'What GENESIS can see and change. It works inside this folder only.');
  box.replaceChildren(page);
  const layout = h('div', { class: 'files' });
  const list = h('div', { class: 'files-list', role: 'navigation', 'aria-label': 'Workspace files' });
  const viewer = h('div', { class: 'files-view', 'aria-live': 'polite' });
  layout.append(list, viewer);
  page.append(layout);

  const showFile = async path => {
    fileState.open = path;
    viewer.replaceChildren(h('p', { class: 'sub', style: 'color:var(--dusk)', text: 'Opening…' }));
    try {
      const f = await api('/api/workspace/file?path=' + encodeURIComponent(path));
      const rows = f.content.split('\n');
      if (rows.length > 1 && rows[rows.length - 1] === '') rows.pop();
      viewer.replaceChildren(
        h('div', { class: 'fv-head' },
          h('div', {}, h('b', { text: f.name }), h('small', { text: ' ' + fmtSize(f.size) + ' · ' + rows.length + ' lines' })),
          h('div', { class: 'acts' },
            h('button', { class: 'btn', type: 'button', text: 'Copy', onclick: () => navigator.clipboard.writeText(f.content).then(() => toast('Copied', 'good'), () => toast('Copy failed', 'bad')) }),
            h('button', { class: 'btn primary', type: 'button', text: 'Ask GENESIS', onclick: () => { go('chat'); const i = $('#input'); i.value = `Read ${f.path} and explain what it does.`; autosize(); $('#send').disabled = false; i.focus(); } }))),
        h('div', { class: 'code' },
          h('pre', { class: 'gutter', 'aria-hidden': 'true', text: rows.map((_, i) => i + 1).join('\n') }),
          h('pre', { class: 'src', tabindex: '0', 'aria-label': 'Contents of ' + f.name, text: f.content })));
    } catch (e) {
      viewer.replaceChildren(empty('Cannot open this file', e.message));
    }
    $$('.fl-item', list).forEach(el => el.classList.toggle('sel', el.dataset.path === path));
  };

  const showDir = async path => {
    fileState.path = path;
    try {
      const d = await api('/api/workspace/tree?path=' + encodeURIComponent(path));
      const parts = path ? path.split('/') : [];
      const crumbs = h('nav', { class: 'crumbs', 'aria-label': 'Path' },
        h('button', { type: 'button', text: 'workspace', onclick: () => showDir('') }),
        parts.map((part, i) => [' / ', h('button', { type: 'button', text: part, onclick: () => showDir(parts.slice(0, i + 1).join('/')) })]));
      const rows = d.entries.map(en => h('button', {
        type: 'button', class: 'fl-item' + (en.path === fileState.open ? ' sel' : ''), dataset: { path: en.path },
        onclick: () => en.type === 'dir' ? showDir(en.path) : showFile(en.path),
      }, h('span', { class: 'ic', 'aria-hidden': 'true', text: en.type === 'dir' ? '▸' : '·' }), h('span', { class: 'nm', text: en.name }),
        en.type === 'file' ? h('small', { text: fmtSize(en.size) }) : null));
      list.replaceChildren(crumbs, ...(rows.length ? rows : [empty('This folder is empty', 'Ask GENESIS to create a file and it will appear here.')]),
        h('button', { class: 'btn', type: 'button', text: 'Refresh', onclick: () => showDir(fileState.path) }));
    } catch (e) { list.replaceChildren(empty('Cannot open this folder', e.message)); }
  };

  viewer.append(empty('Pick a file', 'Choose a file on the left to read it here.'));
  await showDir(fileState.path);
  if (fileState.open) showFile(fileState.open);
}


// ---------- explorer ----------
const BUDGET_LABELS = [
  ['max_runs_per_day', 'Research runs per day'], ['max_results_per_run', 'Results per run'],
  ['min_minutes_between_runs', 'Minutes between runs'], ['idle_minutes', 'Idle minutes before starting'],
];
const KIND_LABEL = { trends: 'Trends', language: 'Language', custom: 'Custom' };
const SOURCE_LABEL = { web: 'Web', youtube: 'YouTube', github: 'GitHub' };
let explorerPoll = null;

async function renderExplorer() {
  const view = $('#view-explorer');
  clearInterval(explorerPoll);
  const page = pageShell('Explorer', 'While you are away, GENESIS can read up on current trends and on how people write. Nothing it finds is trusted until you approve it.');
  const status = h('div', { class: 'xp-status' });
  const body = h('div');
  view.replaceChildren(page);
  page.append(status, h('div', { class: 'bar' }, tabs([['inbox', 'Inbox'], ['topics', 'Topics'], ['activity', 'Activity'], ['budgets', 'Limits']], app.xpTab || 'inbox', v => { app.xpTab = v; draw(); })), body);
  let st = null;

  const act = async (fn, okMsg) => {
    try { await fn(); if (okMsg) toast(okMsg, 'good'); await load(); } catch (e) { toast(e.message, 'bad'); }
  };

  const drawStatus = () => {
    const on = st.enabled;
    status.replaceChildren(
      h('div', {},
        h('b', { text: st.running ? `Researching “${st.running}”…` : on ? 'Explorer is on' : st.level ? 'Explorer is paused' : 'Explorer is off' }),
        h('small', { text: on ? ` Works after ${st.budgets.idle_minutes} idle minutes · ${st.runs_today} of ${st.budgets.max_runs_per_day} runs today` : st.level ? ' Resume it to let GENESIS research again.' : ' Turn it on to give GENESIS the Explorer autonomy level.' }),
        st.last_error ? h('div', { class: 'setup-error', role: 'alert', text: st.last_error }) : null),
      h('div', { class: 'acts' },
        !st.level ? h('button', { class: 'btn primary', type: 'button', text: 'Turn on', onclick: () => act(() => api('/api/explorer/level', { method: 'POST', body: { enabled: true } }), 'Explorer is on') })
          : [h('button', { class: 'btn', type: 'button', text: st.paused ? 'Resume' : 'Pause', onclick: () => act(() => api('/api/explorer/pause', { method: 'POST', body: { paused: !st.paused } })) }),
             h('button', { class: 'btn', type: 'button', text: 'Turn off', onclick: () => act(() => api('/api/explorer/level', { method: 'POST', body: { enabled: false } }), 'Back to Trusted') })],
        h('button', { class: 'btn', type: 'button', text: 'Research now', disabled: !!st.running, onclick: () => act(() => api('/api/explorer/run', { method: 'POST', body: {} }), 'Research started') })));
    if (st.running) explorerPoll = setInterval(() => { if (app.view !== 'explorer') clearInterval(explorerPoll); else load(); }, 3000);
  };

  const drawInbox = async () => {
    body.replaceChildren(h('p', { class: 'sub', style: 'color:var(--dusk)', text: 'Loading…' }));
    const { notes } = await api('/api/explorer/inbox');
    if (!notes.length) { body.replaceChildren(empty('Nothing to review', 'Notes GENESIS writes while idle will wait here. Try “Research now”.')); return; }
    body.replaceChildren(...notes.map(n => h('article', { class: 'xp-note' },
      h('h3', { text: n.title }),
      h('p', { class: 'warnline', text: 'Unverified. Written from web snippets: check the sources before you rely on it.' }),
      h('div', { class: 'xp-sum', text: n.summary }),
      h('details', {}, h('summary', { text: `${n.sources.length} sources` }),
        h('ul', {}, n.sources.map(x => h('li', {}, `[${x.n}] `, link(x.url, x.title), x.origin && x.origin !== 'web' ? h('span', { class: 'tag', text: SOURCE_LABEL[x.origin] || x.origin }) : null)))),
      h('div', { class: 'acts' },
        h('button', { class: 'btn primary', type: 'button', text: 'Add to Library', onclick: () => act(() => api(`/api/explorer/inbox/${n.id}`, { method: 'POST', body: { decision: 'approve' } }), 'Added to the Library') }),
        h('button', { class: 'btn danger', type: 'button', text: 'Reject', onclick: () => act(() => api(`/api/explorer/inbox/${n.id}`, { method: 'POST', body: { decision: 'reject' } }), 'Rejected') })))));
  };

  const drawTopics = () => {
    const title = h('input', { placeholder: 'Topic, for example Baileys updates', 'aria-label': 'Topic title', maxlength: 120 });
    const query = h('input', { placeholder: 'What to search for', 'aria-label': 'Search query', maxlength: 300 });
    const picks = Object.fromEntries(Object.keys(SOURCE_LABEL).map(k => [k, h('input', { type: 'checkbox', checked: k === 'web', id: 'src-' + k })]));
    body.replaceChildren(
      h('ul', { class: 'xp-topics' }, st.topics.map(t => h('li', {},
        h('label', {}, h('input', { type: 'checkbox', checked: !!t.enabled, onchange: e => act(() => api(`/api/explorer/topics/${t.id}`, { method: 'PATCH', body: { enabled: e.target.checked } })) }),
          ' ', h('b', { text: t.title }), h('span', { class: 'tag', text: KIND_LABEL[t.kind] || t.kind }), (t.sources || ['web']).map(x => h('span', { class: 'tag', text: SOURCE_LABEL[x] || x }))),
        h('small', { text: t.query + (t.last_run_at ? ' · last ' + ago(t.last_run_at) : ' · never researched') }),
        h('span', { class: 'acts' },
          h('button', { class: 'btn', type: 'button', text: 'Research', disabled: !!st.running, onclick: () => act(() => api('/api/explorer/run', { method: 'POST', body: { topic_id: t.id } }), 'Research started') }),
          h('button', { class: 'btn danger', type: 'button', text: 'Remove', onclick: () => act(() => api(`/api/explorer/topics/${t.id}`, { method: 'DELETE' })) }))))),
      h('div', { class: 'xp-add' }, title, query,
        h('div', { class: 'xp-sources', role: 'group', 'aria-label': 'Where to look' },
          Object.entries(SOURCE_LABEL).map(([k, label]) => h('label', {}, picks[k], ' ' + label))),
        h('small', { style: 'color:var(--dusk)', text: 'YouTube and GitHub are read-only and public: no account, no downloads.' }),
        h('button', { class: 'btn primary', type: 'button', text: 'Add topic', onclick: () => act(() => api('/api/explorer/topics', { method: 'POST', body: { title: title.value, query: query.value, sources: Object.keys(picks).filter(k => picks[k].checked) } }), 'Topic added') })));
  };

  const drawActivity = async () => {
    const { entries } = await api('/api/explorer/audit');
    body.replaceChildren(entries.length ? h('ul', { class: 'xp-audit' }, entries.map(e => h('li', { class: e.status },
      h('time', { text: ago(e.created_at) }), h('b', { text: e.actor + ' · ' + e.action.replace(/_/g, ' ') }), ' ', e.target, e.detail ? h('small', { text: ' ' + e.detail }) : null)))
      : empty('No activity yet', 'Everything GENESIS does on its own is recorded here.'));
  };

  const drawBudgets = () => {
    const inputs = {};
    body.replaceChildren(h('p', { class: 'lead', text: 'Explorer stops by itself when it reaches these limits.' }),
      h('div', { class: 'xp-budgets' }, BUDGET_LABELS.map(([key, label]) => {
        inputs[key] = h('input', { type: 'number', min: '1', value: String(st.budgets[key]), id: 'b-' + key });
        return h('div', {}, h('label', { for: 'b-' + key, text: label }), inputs[key]);
      })),
      h('button', { class: 'btn primary', type: 'button', text: 'Save limits', onclick: () => act(() => api('/api/explorer/budgets', { method: 'POST', body: Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, parseInt(i.value, 10)])) }), 'Limits saved') }));
  };

  const draw = () => {
    const tab = app.xpTab || 'inbox';
    if (tab === 'inbox') drawInbox().catch(e => body.replaceChildren(empty('Cannot load the inbox', e.message)));
    else if (tab === 'topics') drawTopics();
    else if (tab === 'activity') drawActivity().catch(e => body.replaceChildren(empty('Cannot load activity', e.message)));
    else drawBudgets();
  };
  const load = async () => {
    clearInterval(explorerPoll);
    try { st = await api('/api/explorer/state'); } catch (e) { status.replaceChildren(empty('Explorer is unavailable', e.message)); return; }
    drawStatus(); draw();
  };
  await load();
}

// ---------- views ----------
function pageShell(title, lead) {
  return h('div', { class: 'col page' }, h('h2', { text: title }), h('p', { class: 'lead', text: lead }));
}
function empty(title, text) { return h('div', { class: 'empty' }, h('b', { text: title }), text); }
async function guard(btn, fn) {
  btn.disabled = true;
  try { await fn(); } catch (e) { toast(e.message, 'bad'); } finally { btn.disabled = false; }
}

async function renderMissions() {
  const view = $('#view-missions');
  const page = pageShell('Missions', 'Break a goal into tasks, then let GENESIS work through them one step at a time.');
  const title = h('input', { id: 'm-title', placeholder: 'What should GENESIS achieve?', maxlength: 160, 'aria-label': 'Mission title' });
  const desc = h('textarea', { rows: 2, placeholder: 'Details (optional)', 'aria-label': 'Mission details' });
  const add = h('button', { class: 'btn primary', type: 'button', text: 'Create mission', onclick: () => guard(add, async () => {
    if (!title.value.trim()) { title.focus(); throw new Error('Give the mission a title.'); }
    await api('/api/missions', { method: 'POST', body: { title: title.value.trim(), description: desc.value.trim(), priority: 3 } });
    toast('Mission created', 'good'); renderMissions();
  }) });
  page.append(h('div', { class: 'form' }, title, desc, h('div', {}, add)));
  const rows = h('div', { class: 'rows' });
  page.append(rows);
  const exp = h('div');
  view.replaceChildren(page);
  let missions = [];
  try { missions = (await api('/api/missions')).missions; } catch (e) { toast(e.message, 'bad'); }
  page.append(exp); drawExperiences(exp);
  if (!missions.length) { rows.replaceWith(empty('No missions yet', 'Create one above and GENESIS will plan the steps.')); return; }
  for (const m of missions) {
    const more = h('div', { class: 'more' }); more.hidden = true;
    const showTasks = async () => {
      if (!more.hidden) { more.hidden = true; return; }
      const { tasks } = await api(`/api/missions/${m.id}/tasks`);
      more.replaceChildren(tasks.length ? h('ol', { style: 'margin:8px 0 0;padding-inline-start:1.2em;color:var(--dusk)' }, tasks.map(t => h('li', {}, `${t.title} `, h('span', { class: 'pill', text: t.status })))) : h('p', { style: 'color:var(--dusk);margin:8px 0 0', text: 'No tasks yet. Plan the mission first.' }));
      more.hidden = false;
    };
    const planBtn = h('button', { class: 'btn', type: 'button', text: 'Plan', onclick: () => guard(planBtn, async () => { await api(`/api/missions/${m.id}/plan`, { method: 'POST' }); toast('Plan ready', 'good'); more.hidden = true; await showTasks(); }) });
    const runBtn = h('button', { class: 'btn primary', type: 'button', text: 'Run next step', onclick: () => guard(runBtn, async () => { setOrb('working'); try { await api(`/api/missions/${m.id}/run`, { method: 'POST' }); toast('Step finished', 'good'); } finally { setOrb(restingState()); } more.hidden = true; await showTasks(); renderMissions(); }) });
    rows.append(h('div', { class: 'row' },
      h('span', { class: 'lamp ' + m.status }), h('span', { class: 't', text: m.title }),
      h('div', { class: 'acts' }, h('button', { class: 'btn', type: 'button', text: 'Tasks', onclick: () => guard(planBtn, showTasks) }), planBtn, runBtn),
      h('span', { class: 'm' }, h('span', { class: 'pill', text: m.status }), m.description || 'No description'), more));
  }
}

async function renderMemory() {
  const view = $('#view-memory');
  const page = pageShell('Memory', 'What GENESIS keeps between conversations. You decide what stays.');
  let filter = '';
  const type = h('select', { 'aria-label': 'Memory type' }, ['semantic', 'episodic', 'procedural'].map(t => h('option', { value: t, text: t })));
  const text = h('textarea', { rows: 2, placeholder: 'Something GENESIS should remember', 'aria-label': 'Memory text' });
  const save = h('button', { class: 'btn primary', type: 'button', text: 'Save memory', onclick: () => guard(save, async () => {
    if (!text.value.trim()) { text.focus(); throw new Error('Write what GENESIS should remember.'); }
    await api('/api/memories', { method: 'POST', body: { memory_type: type.value, content: text.value.trim() } });
    toast('Saved', 'good'); text.value = ''; draw();
  }) });
  const summaryRows = h('div', { class: 'rows' });
  const candidateRows = h('div', { class: 'rows' });
  const summarize = h('button', { class: 'btn', type: 'button', text: 'Summarize current conversation', disabled: !app.activeId, onclick: () => guard(summarize, async () => {
    if (!app.activeId) throw new Error('Open a conversation first.');
    const result = await api(`/api/sessions/${app.activeId}/memory-summary`, { method: 'POST' });
    summaryRows.replaceChildren(h('div', { class: 'row' }, h('span', { class: 't', text: result.summary.summary }), h('span', { class: 'm', text: 'Local summary · not saved as long-term memory' })));
  }) });
  const extract = h('button', { class: 'btn primary', type: 'button', text: 'Find memory candidates', disabled: !app.activeId, onclick: () => guard(extract, async () => {
    if (!app.activeId) throw new Error('Open a conversation first.');
    const result = await api(`/api/sessions/${app.activeId}/memory-extract`, { method: 'POST' });
    toast(`${result.candidates.length} candidate(s) proposed`, 'good');
    await drawCandidates();
  }) });
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Filter by type' });
  for (const [val, label] of [['', 'All'], ['semantic', 'Facts'], ['episodic', 'Events'], ['procedural', 'How-to']]) {
    seg.append(h('button', { type: 'button', 'aria-pressed': String(val === filter), text: label, onclick: e => { filter = val; $("button", seg).forEach(b => b.setAttribute("aria-pressed", String(b === e.currentTarget))); draw(); } }));
  }
  const rows = h('div', { class: 'rows' });
  page.append(
    h('div', { class: 'form' }, h('label', {}, 'Type', type), text, h('div', {}, save)),
    h('section', { class: 'panel' }, h('h3', { text: 'Conversation memory' }), h('p', { class: 'lead', text: 'Summaries stay separate. Candidate memories require exact user evidence and Observer verification before they can be saved.' }), h('div', { class: 'acts' }, summarize, extract), summaryRows, candidateRows),
    h('div', { class: 'bar' }, seg), rows
  );
  view.replaceChildren(page);
  async function drawCandidates() {
    candidateRows.replaceChildren();
    if (!app.activeId) return;
    let candidates = [];
    try { candidates = (await api('/api/memory-candidates?session_id=' + encodeURIComponent(app.activeId))).candidates; }
    catch (e) { toast(e.message, 'bad'); return; }
    if (!candidates.length) { candidateRows.append(empty('No pending candidates', 'GENESIS has no unreviewed memory suggestions for this conversation.')); return; }
    for (const candidate of candidates) {
      const detail = h('span', { class: 'm', text: 'Evidence: ' + candidate.evidence });
      const actions = h('div', { class: 'acts' });
      const verify = h('button', { class: 'btn', type: 'button', text: 'Verify with Observer', onclick: () => guard(verify, async () => {
        const review = (await api(`/api/memory-candidates/${candidate.id}/verify`, { method: 'POST' })).review;
        detail.textContent = `Observer: ${review.status} — ${review.reason}`;
        actions.replaceChildren();
        if (review.status === 'verified') {
          const related = (await api(`/api/memory-candidates/${candidate.id}/related`)).related;
          if (related.length) {
            detail.textContent += ' · Related memories need review: ' + related.map(item => item.relation).join(', ');
          } else {
            const accept = h('button', { class: 'btn primary', type: 'button', text: 'Accept memory', onclick: () => guard(accept, async () => {
              await api(`/api/memory-candidates/${candidate.id}`, { method: 'POST', body: { decision: 'accept' } });
              toast('Memory accepted', 'good'); drawCandidates(); draw();
            }) });
            actions.append(accept);
          }
        }
      }) });
      const reject = h('button', { class: 'btn danger', type: 'button', text: 'Reject', onclick: () => guard(reject, async () => {
        await api(`/api/memory-candidates/${candidate.id}`, { method: 'POST', body: { decision: 'reject' } });
        drawCandidates();
      }) });
      actions.append(verify, reject);
      candidateRows.append(h('div', { class: 'row' }, h('span', { class: 'lamp pending' }), h('span', { class: 't', text: candidate.content }), actions, h('span', { class: 'm' }, h('span', { class: 'pill', text: candidate.memory_type }), detail)));
    }
  }
  async function draw() {
    rows.replaceChildren();
    let list = [];
    try { list = (await api('/api/memories' + (filter ? '?memory_type=' + filter : ''))).memories; } catch (e) { toast(e.message, 'bad'); }
    if (!list.length) { rows.append(empty('Nothing saved yet', 'Add a memory above, or let GENESIS propose some after a conversation.')); return; }
    for (const m of list) rows.append(h('div', { class: 'row' },
      h('span', { class: 'lamp active' }), h('span', { class: 't', text: m.content }),
      h('div', { class: 'acts' }, h('button', { class: 'btn danger', type: 'button', 'aria-label': 'Forget this memory', text: 'Forget', onclick: async () => { try { await api('/api/memories/' + m.id, { method: 'DELETE' }); draw(); } catch (e) { toast(e.message, 'bad'); } } })),
      h('span', { class: 'm' }, h('span', { class: 'pill', text: m.memory_type }), `${Math.round(m.confidence * 100)}% sure · ${ago(m.updated_at)}`)));
  }
  draw();
  drawCandidates();
}

async function renderSkills() {
  const view = $('#view-skills');
  const page = pageShell('Skills', 'Reusable know-how you review before GENESIS may use it. Test a skill in the terminal with /eval skill, and the evidence shows up here.');
  const name = h('input', { placeholder: 'Skill name', 'aria-label': 'Skill name', maxlength: 100 });
  const desc = h('input', { placeholder: 'What it is for', 'aria-label': 'Skill description', maxlength: 500 });
  const ins = h('textarea', { rows: 3, placeholder: 'Instructions GENESIS should follow', 'aria-label': 'Skill instructions' });
  const add = h('button', { class: 'btn primary', type: 'button', text: 'Create draft', onclick: () => guard(add, async () => {
    if (![name, desc, ins].every(f => f.value.trim())) throw new Error('Fill in the name, purpose and instructions.');
    await api('/api/skills', { method: 'POST', body: { name: name.value.trim(), description: desc.value.trim(), instructions: ins.value.trim() } });
    toast('Draft created. Submit it for review when ready.', 'good'); renderSkills();
  }) });
  const rows = h('div', { class: 'rows' });
  page.append(h('div', { class: 'form' }, name, desc, ins, h('div', {}, add)), rows);
  view.replaceChildren(page);
  let skills = [];
  try { skills = (await api('/api/skills')).skills; } catch (e) { toast(e.message, 'bad'); }
  if (!skills.length) { rows.replaceWith(empty('No skills yet', 'Write one above. It stays a draft until you approve it.')); return; }
  for (const s of skills) {
    const act = (label, path, body, cls = '') => h('button', { class: 'btn ' + cls, type: 'button', text: label, onclick: e => guard(e.currentTarget, async () => { await api(`/api/skills/${s.id}/${path}`, { method: 'POST', body }); renderSkills(); }) });
    const acts = h('div', { class: 'acts' });
    if (s.status === 'draft') acts.append(act('Submit for review', 'submit', undefined, 'primary'));
    if (s.status === 'pending') acts.append(act('Approve', 'review', { decision: 'approve' }, 'primary'), act('Reject', 'review', { decision: 'reject' }, 'danger'));
    if (s.status === 'active') acts.append(act('Disable', 'disable', undefined, 'danger'));
    const ev = h('span', { class: 'evidence' });
    rows.append(h('div', { class: 'row' }, h('span', { class: 'lamp ' + s.status }), h('span', { class: 't', text: s.name }), acts,
      h('span', { class: 'm' }, h('span', { class: 'pill', text: s.status }), h('span', { class: 'pill', text: 'v' + s.version }), s.description, ' ', ev)));
    api(`/api/skills/${s.id}/evidence`).then(d => {
      const e = d.evidence;
      if (!e) { ev.textContent = 'Not tested yet.'; return; }
      ev.textContent = `Benchmark: ${e.verdict} (${e.delta >= 0 ? '+' : ''}${Math.round(e.delta * 100)} pts)`;
      ev.className = 'evidence ' + (/improved/.test(e.verdict) ? 'good' : e.verdict === 'no change' ? '' : e.verdict === 'mixed' ? 'mixed' : 'bad');
    }).catch(() => {});
  }
}

function chart(points) {
  const W = 700, H = 190, P = { l: 34, r: 12, t: 12, b: 24 };
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('class', 'chart'); svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'Benchmark score over time: ' + points.map(p => Math.round(p.score * 100) + '%').join(', '));
  const x = i => P.l + (points.length === 1 ? (W - P.l - P.r) / 2 : i * (W - P.l - P.r) / (points.length - 1));
  const y = v => P.t + (1 - v) * (H - P.t - P.b);
  let html = '';
  for (const g of [0, .25, .5, .75, 1]) html += `<line class="grid" x1="${P.l}" x2="${W - P.r}" y1="${y(g)}" y2="${y(g)}"/><text x="4" y="${y(g) + 4}">${Math.round(g * 100)}%</text>`;
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p.score).toFixed(1)}`).join(' ');
  if (points.length > 1) html += `<path class="area" d="${d} L${x(points.length - 1)} ${y(0)} L${x(0)} ${y(0)}Z"/>`;
  html += `<path class="line" d="${d}"/>` + points.map((p, i) => `<circle class="pt" cx="${x(i).toFixed(1)}" cy="${y(p.score).toFixed(1)}" r="4"/>`).join('');
  svg.innerHTML = html;
  return svg;
}

async function renderEvolution() {
  const view = $('#view-evolution');
  const page = pageShell('Evolution', 'GENESIS learns from evidence, not guesses. Repeated task outcomes can become reviewable lessons and, only after approval, draft Skills.');
  view.replaceChildren(page);
  let d;
  try { d = await api('/api/evolution'); } catch (e) { page.append(empty('Could not load progress', e.message)); return; }
  const c = d.counts;
  const runBtn = h('button', { class: 'btn primary', type: 'button', text: d.timeline.length ? 'Measure again' : 'Measure now', onclick: () => guard(runBtn, async () => {
    runBtn.textContent = 'Measuring…'; setOrb('working');
    try {
      const { run } = await api('/api/evolution/run', { method: 'POST' });
      toast(`Score ${Math.round(run.score * 100)}% on ${run.model}`, 'good');
    } finally { setOrb(restingState()); }
    renderEvolution();
  }) });
  page.append(h('div', { class: 'bar' }, runBtn, h('span', { style: 'color:var(--dusk);font-size:13px', text: 'Runs a short fixed set of tasks on your current model. It can take a minute.' })));
  page.append(h('p', { style: 'margin:0 0 18px;color:var(--dusk)' }, `${c.skills_active} active ${c.skills_active === 1 ? 'skill' : 'skills'} · ${c.memories} ${c.memories === 1 ? 'memory' : 'memories'} · ${c.documents} ${c.documents === 1 ? 'document' : 'documents'}`));
  if (!d.timeline.length) {
    page.append(empty('No benchmark baseline yet', 'Press Measure now to see where GENESIS starts. Evidence review is available below.'));
  } else {
    const last = d.timeline[d.timeline.length - 1], first = d.timeline[0];
    page.append(h('h3', { style: 'margin:0', text: `Baseline score: ${Math.round(last.score * 100)}%` }),
      h('p', { style: 'margin:2px 0 6px;color:var(--dusk);font-size:14px', text: `${d.timeline.length} run${d.timeline.length > 1 ? 's' : ''}, from ${Math.round(first.score * 100)}% on ${last.model}. Rule-based tasks only: this shows measured behaviour, not general intelligence.` }),
      chart(d.timeline));
    const body = h('tbody', {}, d.runs.map(r => h('tr', {}, h('td', { text: ago(r.created_at) }), h('td', { text: r.label }), h('td', { text: r.suite }), h('td', { text: Math.round(r.score * 100) + '%' }), h('td', { text: `${r.passed}/${r.total}` }))));
    page.append(h('h3', { text: 'Recent benchmark runs' }), h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl' },
      h('thead', {}, h('tr', {}, ['When', 'Condition', 'Suite', 'Score', 'Passed'].map(t => h('th', { text: t })))), body)));
  }

  const feedbackSection = h('section', { class: 'notice', style: 'margin-top:22px' },
    h('div', { class: 'row' }, h('strong', { text: 'Evolution Feedback Loop' }),
      h('span', { class: 'pill', text: 'read-only analysis' })),
    h('p', { class: 'lead', text: 'Cross-check benchmark regressions, recurring task failures and repeated blocked experiences. Findings keep links to their original evidence; no Skill or memory is changed automatically.' }));
  const feedbackActions = h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap;margin:10px 0' });
  const feedbackRun = h('button', { class: 'btn primary', type: 'button', text: 'Analyze improvement signals', onclick: () => guard(feedbackRun, async () => {
    const report = await api('/api/evolution/feedback/analyze', { method: 'POST' });
    toast(`Feedback scan: ${report.findings_count} finding(s).`);
    renderFeedback(report);
  }) });
  feedbackActions.append(feedbackRun);
  const feedbackResults = h('div', { style: 'display:grid;gap:10px' });
  feedbackSection.append(feedbackActions, feedbackResults);
  page.append(feedbackSection);

  function renderFeedback(report) {
    feedbackResults.replaceChildren();
    if (!report.findings.length) {
      feedbackResults.append(empty('No improvement signals found', 'Run more comparable benchmark baselines or complete additional tasks to build evidence.'));
      return;
    }
    feedbackResults.append(h('p', { style: 'color:var(--dusk);font-size:13px', text: `${report.findings_count} finding(s) · ${report.sources.benchmark_runs_examined} benchmark runs · ${report.sources.experience_records_examined} experience records` }));
    for (const finding of report.findings) {
      const evidenceText = JSON.stringify(finding.evidence, null, 2);
      feedbackResults.append(h('article', { class: 'notice' },
        h('div', { class: 'row' }, h('strong', { text: finding.title }), h('span', { class: 'pill', text: finding.severity })),
        h('p', { text: finding.summary }),
        h('p', { style: 'color:var(--dusk);font-size:13px', text: finding.recommendation }),
        h('details', {}, h('summary', { text: 'Inspect evidence' }), h('pre', { style: 'white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px', text: evidenceText }))));
    }
    feedbackResults.append(h('p', { style: 'color:var(--dusk);font-size:12px', text: 'Analysis is read-only. Re-run benchmarks to confirm signals; review every proposal before changing Skills.' }));
  }
  api('/api/evolution/feedback/latest').then(renderFeedback).catch(() => {
    feedbackResults.append(empty('No feedback report yet', 'Run an analysis to inspect improvement signals.'));
  });

  page.append(h('h3', { style: 'margin-top:28px', text: 'Experience → reviewed lessons' }),
    h('p', { class: 'lead', text: 'GENESIS groups only identical normalized task instructions. It does not infer a rule from one success, and nothing is activated automatically.' }));
  const controls = h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap;margin-top:10px' });
  const support = h('input', { type: 'number', min: 2, max: 20, value: 2, style: 'width:76px', 'aria-label': 'Minimum repeated attempts' });
  const analyze = h('button', { class: 'btn primary', type: 'button', text: 'Analyze experiences', onclick: () => guard(analyze, async () => {
    const result = await api('/api/evolution/analyze', { method: 'POST', body: { min_support: Number(support.value), limit: 200 } });
    toast(`Evolution scan: ${result.created} new · ${result.updated} refreshed proposal(s).`);
    await loadProposals();
  }) });
  controls.append(h('label', { style: 'color:var(--dusk);font-size:13px' }, 'Minimum attempts ', support), analyze);
  page.append(controls);
  const proposals = h('div', { style: 'display:grid;gap:12px' });
  page.append(proposals);

  async function loadProposals() {
    const data = await api('/api/evolution/proposals');
    proposals.replaceChildren();
    if (!data.proposals.length) {
      proposals.append(empty('No lesson proposals yet', 'Complete similar tasks at least twice, then analyze experiences.'));
      return;
    }
    for (const item of data.proposals) {
      const card = h('section', { class: 'notice' },
        h('div', { class: 'row' }, h('strong', { text: item.title }), h('span', { class: 'pill', text: item.status })),
        h('p', { text: item.pattern }),
        h('p', { style: 'color:var(--dusk);font-size:13px', text: `${item.evidence_count} observations · ${item.completed_count} completed · ${item.blocked_count} blocked · ${item.failed_count} failed · completion ratio ${Math.round(item.confidence * 100)}%` }),
        h('p', { style: 'color:var(--dusk);font-size:13px', text: 'Evidence IDs: ' + item.evidence_ids.join(', ') }));
      const actions = h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap;margin-top:10px' });
      if (item.status === 'pending') {
        for (const [label, decision] of [['Accept lesson', 'accept'], ['Reject', 'reject']]) {
          const button = h('button', { class: 'btn', type: 'button', text: label, onclick: () => guard(button, async () => {
            await api('/api/evolution/proposals/' + item.id + '/review', { method: 'POST', body: { decision } });
            await loadProposals();
          }) });
          actions.append(button);
        }
      }
      if (item.status === 'accepted') {
        const draft = h('button', { class: 'btn primary', type: 'button', text: item.skill_id ? 'Open Skill draft in Skills' : 'Create Skill draft', onclick: () => guard(draft, async () => {
          const result = await api('/api/evolution/proposals/' + item.id + '/skill-draft', { method: 'POST' });
          toast('Skill draft created. It is not active; review it in Skills.');
          go('skills');
        }) });
        actions.append(draft);
      }
      card.append(actions);
      proposals.append(card);
    }
  }
  try { await loadProposals(); } catch (e) { proposals.append(empty('Could not load proposals', e.message)); }
}


async function renderArtifacts() {
  const view = $('#view-artifacts');
  const page = pageShell(
    'Artifact Engine',
    'Build small web experiences in GENESIS. Edit HTML, preview changes instantly and keep everything in your local database.'
  );
  view.replaceChildren(page);

  const layout = h('div', { class: 'artifact-layout' });
  const library = h('section', { class: 'artifact-library' });
  const editor = h('section', { class: 'artifact-editor' });
  layout.append(library, editor);
  page.append(layout);

  const starter = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>My GENESIS artifact</title>
  <style>
    body { font: 16px system-ui; padding: 2rem; background: #101827; color: #eef4ff; }
    button { padding: .7rem 1rem; border: 0; border-radius: 9px; background: #70d9bd; color: #07130f; cursor: pointer; }
  </style>
</head>
<body>
  <h1>Hello from GENESIS</h1>
  <p>Edit this HTML and watch the preview update.</p>
  <button onclick="document.querySelector('p').textContent = 'It works!'">Try it</button>
</body>
</html>`;

  const title = h('input', {
    type: 'text', maxlength: '120', placeholder: 'Artifact title',
    class: 'artifact-input', autocomplete: 'off', 'aria-label': 'Artifact title',
  });
  const description = h('input', {
    type: 'text', maxlength: '500', placeholder: 'Short description',
    class: 'artifact-input', autocomplete: 'off', 'aria-label': 'Artifact description',
  });
  const source = h('textarea', {
    class: 'artifact-source', spellcheck: 'false', autocapitalize: 'off',
    autocomplete: 'off', autocorrect: 'off', 'aria-label': 'HTML source',
  });
  source.value = starter;

  const frame = h('iframe', {
    class: 'artifact-preview', title: 'Sandboxed artifact preview', sandbox: 'allow-scripts',
    loading: 'lazy',
  });
  const actions = h('div', { class: 'bar artifact-actions' });
  const save = h('button', { class: 'btn primary', type: 'button', text: 'Save artifact' });
  const fresh = h('button', { class: 'btn', type: 'button', text: 'New artifact' });
  const refresh = h('button', { class: 'btn', type: 'button', text: 'Refresh now' });
  const remove = h('button', { class: 'btn danger', type: 'button', text: 'Delete' });
  const status = h('span', { class: 'sub artifact-status', text: 'New · not saved' });
  const size = h('span', { class: 'pill artifact-size', text: '0 / 200 KB' });
  actions.append(save, fresh, remove, status, size);

  const previewBar = h('div', { class: 'bar artifact-preview-bar' },
    h('strong', { text: 'Live preview' }),
    h('span', { class: 'pill', text: 'Sandboxed · local only' }),
    refresh
  );
  editor.append(
    h('div', { class: 'form artifact-fields' },
      h('label', {}, 'Name', title),
      h('label', {}, 'Description', description)
    ),
    h('div', { class: 'bar artifact-code-bar' },
      h('strong', { text: 'HTML editor' }),
      h('span', { class: 'sub', text: 'Ctrl/⌘ + Enter to refresh · Ctrl/⌘ + S to save' })
    ),
    source,
    actions,
    previewBar,
    frame
  );

  let selectedId = null;
  let items = [];
  let dirty = false;
  let previewTimer = null;

  const preview = () => {
    clearTimeout(previewTimer);
    const policy = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data: blob:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'\">";
    const html = source.value.trimStart();
    frame.srcdoc = /<head\b/i.test(html)
      ? html.replace(/<head\b[^>]*>/i, head => head + policy)
      : /<!doctype[^>]*>/i.test(html)
        ? html.replace(/<!doctype[^>]*>/i, doctype => doctype + policy)
        : policy + html;
  };
  const updateSize = () => {
    const bytes = new TextEncoder().encode(source.value).length;
    size.textContent = (bytes / 1024).toFixed(1) + ' / 200 KB';
    size.classList.toggle('over-limit', bytes > 200000);
    return bytes;
  };
  const markDirty = () => {
    dirty = true;
    status.textContent = 'Unsaved changes · preview updates automatically';
    updateSize();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(preview, 450);
  };
  const reset = (force = false) => {
    if (dirty && !force && !confirm('Discard your unsaved changes?')) return;
    selectedId = null;
    dirty = false;
    title.value = '';
    description.value = '';
    source.value = starter;
    status.textContent = 'New · not saved';
    save.textContent = 'Save artifact';
    updateSize();
    preview();
    renderList();
  };
  const select = async id => {
    if (dirty && !confirm('Discard your unsaved changes and open this artifact?')) return;
    try {
      const data = await api('/api/artifacts/' + encodeURIComponent(id));
      selectedId = id;
      dirty = false;
      title.value = data.artifact.title;
      description.value = data.artifact.description || '';
      source.value = data.artifact.html;
      status.textContent = 'Saved · ' + ago(data.artifact.updated_at);
      save.textContent = 'Update artifact';
      updateSize();
      preview();
      renderList();
    } catch (e) { toast(e.message, 'bad'); }
  };
  const renderList = () => {
    library.replaceChildren(
      h('div', { class: 'bar' },
        h('strong', { text: 'Your artifacts' }),
        h('span', { class: 'pill', text: String(items.length) })
      )
    );
    if (!items.length) library.append(empty('No artifacts yet', 'Create an HTML experience and save it here.'));
    for (const item of items) {
      const open = h('button', {
        class: 'artifact-item' + (item.id === selectedId ? ' selected' : ''),
        type: 'button', 'aria-current': item.id === selectedId ? 'true' : null,
        onclick: () => select(item.id),
      },
        h('strong', { text: item.title }),
        h('span', { text: item.description || 'HTML artifact' }),
        h('small', { text: ago(item.updated_at) })
      );
      library.append(open);
    }
  };
  const loadList = async () => {
    const data = await api('/api/artifacts');
    items = data.artifacts;
    renderList();
  };
  const saveArtifact = async () => {
    if (!title.value.trim()) {
      title.focus();
      throw new Error('Give your artifact a name before saving.');
    }
    if (updateSize() > 200000) throw new Error('This artifact is larger than the 200 KB limit.');
    const payload = { title: title.value.trim(), description: description.value.trim(), html: source.value };
    const data = await api(selectedId ? '/api/artifacts/' + encodeURIComponent(selectedId) : '/api/artifacts', {
      method: selectedId ? 'PUT' : 'POST', body: payload,
    });
    selectedId = data.artifact.id;
    dirty = false;
    status.textContent = 'Saved just now';
    save.textContent = 'Update artifact';
    await loadList();
    toast('Artifact saved in GENESIS.', 'good');
  };

  save.addEventListener('click', () => guard(save, saveArtifact));
  refresh.addEventListener('click', preview);
  fresh.addEventListener('click', () => reset());
  remove.addEventListener('click', () => guard(remove, async () => {
    if (!selectedId) throw new Error('Select a saved artifact first.');
    if (!confirm('Delete this artifact permanently?')) return;
    await api('/api/artifacts/' + encodeURIComponent(selectedId), { method: 'DELETE' });
    reset(true);
    await loadList();
    toast('Artifact deleted.');
  }));
  for (const field of [title, description, source]) field.addEventListener('input', markDirty);
  source.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      preview();
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault();
      guard(save, saveArtifact);
    }
  });

  updateSize();
  preview();
  try { await loadList(); }
  catch (e) { library.append(empty('Could not load artifacts', e.message)); }
}

async function renderSystem() {
  const view = $('#view-system');
  const page = pageShell('System', 'Everything runs on this device. Here is what GENESIS can use right now.');
  view.replaceChildren(page);
  let s;
  try { s = await api('/api/status'); } catch (e) { page.append(empty('Could not reach GENESIS', e.message)); return; }
  app.status = s;
  page.append(h('h3', { text: 'Model runtimes' }));
  const rows = h('div', { class: 'rows' });
  for (const r of s.model_runtimes) rows.append(h('div', { class: 'row' },
    h('span', { class: 'lamp ' + (r.available ? 'active' : '') }), h('span', { class: 't', text: r.provider }),
    h('span'), h('span', { class: 'm', text: r.available ? `${(r.models || []).length} model(s) · ${r.detail || ''}` : (r.detail || 'Not running') })));
  page.append(rows);
  if (!s.model_runtimes.some(r => r.available)) page.append(h('p', { style: 'color:var(--dusk)', text: 'No model is running. In the terminal, /model install downloads one directly.' }));
  page.append(h('h3', { style: 'margin-top:26px', text: 'Waiting for your approval' }));
  page.append(app.approvals.length ? h('div', {}, app.approvals.map(a => approvalCard(a))) : h('p', { style: 'color:var(--dusk)', text: 'Nothing is waiting.' }));
  page.append(h('h3', { style: 'margin-top:26px', text: 'Tools' }), h('div', { class: 'tools', style: 'padding:0' }, s.available_tools.map(t => h('span', { class: 'tool', text: t }))));
  page.append(h('p', { style: 'margin-top:26px;color:var(--dusk);font-size:13px', text: `GENESIS CORE ${s.version}` }));
}

function tabs(items, current, onPick) {
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Section' });
  for (const [val, label] of items) {
    seg.append(h('button', { type: 'button', 'aria-pressed': String(val === current), text: label, onclick: e => {
      $$('button', seg).forEach(b => b.setAttribute('aria-pressed', String(b === e.currentTarget)));
      onPick(val);
    } }));
  }
  return seg;
}
const link = (href, text) => h('a', { href, target: '_blank', rel: 'noopener noreferrer', text });

// ---------- library: knowledge + research ----------
async function renderLibrary() {
  const view = $('#view-library');
  const page = pageShell('Library', 'Documents GENESIS can search, and web research you review before it is trusted.');
  const body = h('div');
  const pick = which => { body.replaceChildren(); (which === 'research' ? drawResearch : drawKnowledge)(body); };
  page.append(h('div', { class: 'bar' }, tabs([['knowledge', 'Documents'], ['research', 'Research']], app.libTab || 'knowledge', v => { app.libTab = v; pick(v); })), body);
  view.replaceChildren(page);
  pick(app.libTab || 'knowledge');
}

function drawKnowledge(box) {
  const title = h('input', { placeholder: 'Document title', 'aria-label': 'Document title', maxlength: 240 });
  const src = h('input', { placeholder: 'Where it came from (optional)', 'aria-label': 'Source', maxlength: 1000 });
  const text = h('textarea', { rows: 4, placeholder: 'Paste text or Markdown to index', 'aria-label': 'Document text' });
  const add = h('button', { class: 'btn primary', type: 'button', text: 'Index document', onclick: () => guard(add, async () => {
    if (!title.value.trim() || !text.value.trim()) throw new Error('Add a title and some text.');
    await api('/api/knowledge/documents', { method: 'POST', body: { title: title.value.trim(), content: text.value, source_uri: src.value.trim() } });
    toast('Indexed', 'good'); title.value = text.value = src.value = ''; drawDocs();
  }) });
  const q = h('input', { type: 'search', placeholder: 'Search your documents', 'aria-label': 'Search documents' });
  const found = h('div', { class: 'rows' });
  const find = h('button', { class: 'btn', type: 'button', text: 'Search', onclick: () => guard(find, async () => {
    if (!q.value.trim()) { q.focus(); return; }
    const { results } = await api('/api/knowledge/search', { method: 'POST', body: { query: q.value.trim(), limit: 8 } });
    found.replaceChildren(...(results.length ? results.map(r => h('div', { class: 'row' }, h('span', { class: 'lamp active' }), h('span', { class: 't', text: r.citation.title }), h('span'),
      h('span', { class: 'm' }, r.excerpt || r.content || ''))) : [empty('No match', 'Nothing in your documents answers that yet.')]));
  }) });
  q.addEventListener('keydown', e => { if (e.key === 'Enter') find.click(); });
  const docs = h('div', { class: 'rows' });
  box.append(h('div', { class: 'form' }, title, src, text, h('div', {}, add)), h('div', { class: 'form' }, q, h('div', {}, find)), found, h('h3', { text: 'Indexed documents' }), docs);
  async function drawDocs() {
    docs.replaceChildren();
    let list = [];
    try { list = (await api('/api/knowledge/documents')).documents; } catch (e) { toast(e.message, 'bad'); }
    if (!list.length) { docs.append(empty('No documents yet', 'Paste something above and GENESIS can cite it in answers.')); return; }
    for (const d of list) docs.append(h('div', { class: 'row' }, h('span', { class: 'lamp active' }), h('span', { class: 't', text: d.title }),
      h('div', { class: 'acts' }, h('button', { class: 'btn danger', type: 'button', text: 'Remove', 'aria-label': 'Remove ' + d.title, onclick: async () => { try { await api('/api/knowledge/documents/' + d.id, { method: 'DELETE' }); drawDocs(); } catch (e) { toast(e.message, 'bad'); } } })),
      h('span', { class: 'm' }, `${d.chunk_count} ${d.chunk_count === 1 ? 'passage' : 'passages'}${d.source_uri ? ' · ' + d.source_uri : ''}`)));
  }
  drawDocs();
}

function drawResearch(box) {
  let runId = app.researchRun || null;
  const q = h('input', { type: 'search', placeholder: 'What should GENESIS investigate?', 'aria-label': 'Research question', maxlength: 500 });
  const note = h('p', { style: 'color:var(--dusk);font-size:14px;margin:6px 0 0', text: 'Without a search provider, GENESIS searches your own documents. Sources stay untrusted until you approve them.' });
  const list = h('div', { class: 'rows' });
  const report = h('div');
  const focus = h('input', { placeholder: 'Focus for the summary (optional)', 'aria-label': 'Report focus', maxlength: 2000 });
  const gen = h('button', { class: 'btn primary', type: 'button', text: 'Write cited report', onclick: () => guard(gen, async () => {
    if (!runId) throw new Error('Search first, then approve a source.');
    setOrb('working');
    try {
      const { report: r } = await api(`/api/research/runs/${runId}/report`, { method: 'POST', body: { question: focus.value } });
      report.replaceChildren(h('h3', { text: r.title }), h('p', { text: r.summary }),
        ...r.claims.map(c => h('p', {}, h('span', { class: 'pill', text: c.classification }), ' ' + c.text)),
        ...(r.disagreements.length ? [h('h3', { text: 'Where sources disagree' }), ...r.disagreements.map(d => h('p', { text: d }))] : []),
        ...(r.open_questions.length ? [h('h3', { text: 'Still open' }), ...r.open_questions.map(d => h('p', { text: d }))] : []),
        h('p', { style: 'color:var(--dusk);font-size:13px', text: r.notice }),
        h('div', {}, r.sources.map(s => h('div', {}, link(s.url, `${s.id} · ${s.title}`)))));
    } finally { setOrb(restingState()); }
  }) });
  const filterVal = { v: 'pending' };
  const seg = tabs([['pending', 'To review'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['', 'All']], 'pending', v => { filterVal.v = v; drawSources(); });
  const go1 = h('button', { class: 'btn primary', type: 'button', text: 'Search', onclick: () => guard(go1, async () => {
    if (!q.value.trim()) { q.focus(); return; }
    const { research } = await api('/api/research/search', { method: 'POST', body: { query: q.value.trim(), limit: 8 } });
    runId = app.researchRun = research.id; filterVal.v = 'pending';
    $$('button', seg).forEach((b, i) => b.setAttribute('aria-pressed', String(i === 0)));
    note.textContent = `${research.source_count} ${research.source_count === 1 ? 'source' : 'sources'} found (${research.mode}). ${research.notice}`;
    drawSources();
  }) });
  q.addEventListener('keydown', e => { if (e.key === 'Enter') go1.click(); });
  box.append(h('div', { class: 'form' }, q, h('div', {}, go1)), note, h('div', { class: 'bar' }, seg), list,
    h('h3', { text: 'Report' }), h('div', { class: 'form' }, focus, h('div', {}, gen)), report);
  async function drawSources() {
    list.replaceChildren();
    let sources = [];
    try { sources = (await api('/api/research/sources' + (filterVal.v ? '?review_status=' + filterVal.v : ''))).sources; } catch (e) { toast(e.message, 'bad'); }
    if (!sources.length) { list.append(empty('No sources here', 'Ask a question above to collect sources, or switch the filter.')); return; }
    for (const s of sources) {
      const page = h('pre', { class: 'pagetext' }); page.hidden = true;
      const acts = h('div', { class: 'acts' });
      const read = h('button', { class: 'btn', type: 'button', text: s.page_fetched_at ? 'Refresh page' : 'Read page', onclick: () => guard(read, async () => {
        const { page: p } = await api(`/api/research/sources/${s.id}/fetch`, { method: 'POST' });
        page.textContent = p.text + '\n\n' + p.notice; page.hidden = false;
      }) });
      acts.append(read);
      if (s.review_status === 'pending') for (const [label, decision, cls] of [['Approve', 'approved', 'primary'], ['Reject', 'rejected', 'danger']])
        acts.append(h('button', { class: 'btn ' + cls, type: 'button', text: label, onclick: e => guard(e.currentTarget, async () => { await api(`/api/research/sources/${s.id}/review`, { method: 'POST', body: { decision } }); drawSources(); }) }));
      list.append(h('div', { class: 'row' }, h('span', { class: 'lamp ' + (s.review_status === 'approved' ? 'active' : s.review_status === 'pending' ? 'pending' : '') }),
        h('span', { class: 't', text: s.title }), acts,
        h('span', { class: 'm' }, h('span', { class: 'pill', text: s.review_status }), s.snippet, ' ', link(s.url, s.url)), page));
    }
  }
  drawSources();
}

// ---------- learn ----------
async function renderLearn() {
  const view = $('#view-learn');
  const page = pageShell('Learn', 'Tell GENESIS what you want to learn. It builds short lessons and checks your answers.');
  const goal = h('input', { placeholder: 'For example: JavaScript promises', 'aria-label': 'What do you want to learn?', maxlength: 1000 });
  const make = h('button', { class: 'btn primary', type: 'button', text: 'Build a course', onclick: () => guard(make, async () => {
    if (!goal.value.trim()) { goal.focus(); throw new Error('Say what you want to learn.'); }
    setOrb('thinking');
    try { const { course } = await api('/api/learning/courses', { method: 'POST', body: { goal: goal.value.trim() } }); app.course = course.id; toast('Course ready', 'good'); }
    finally { setOrb(restingState()); }
    renderLearn();
  }) });
  page.append(h('div', { class: 'form' }, goal, h('div', {}, make)));
  const rows = h('div', { class: 'rows' }), detail = h('div');
  page.append(rows, detail);
  view.replaceChildren(page);
  let courses = [];
  try { courses = (await api('/api/learning/courses')).courses; } catch (e) { toast(e.message, 'bad'); }
  if (!courses.length) { rows.replaceWith(empty('No courses yet', 'Describe a goal above to get your first lessons.')); return; }
  for (const c of courses) rows.append(h('div', { class: 'row' }, h('span', { class: 'lamp ' + (app.course === c.id ? 'active' : '') }), h('span', { class: 't', text: c.title }),
    h('div', { class: 'acts' }, h('button', { class: 'btn', type: 'button', text: 'Open', onclick: () => { app.course = c.id; showCourse(c.id); } })),
    h('span', { class: 'm' }, `${c.completed_lessons} done · ${c.xp} XP`)));
  async function showCourse(id) {
    const { course } = await api('/api/learning/courses/' + id);
    const feedback = h('div'), answer = h('textarea', { rows: 4, placeholder: 'Write your answer', 'aria-label': 'Your answer' });
    let lesson = null;
    const prompt = h('p', { style: 'color:var(--dusk)', text: 'Pick a lesson to see its exercise.' });
    const submit = h('button', { class: 'btn primary', type: 'button', text: 'Check my answer', disabled: true, onclick: () => guard(submit, async () => {
      setOrb('thinking');
      try {
        const { assessment: a } = await api(`/api/learning/lessons/${lesson.id}/answer`, { method: 'POST', body: { answer: answer.value } });
        feedback.replaceChildren(h('p', {}, h('span', { class: 'pill', text: a.score + '%' }), ' ' + (a.feedback || '')), a.next_step ? h('p', { style: 'color:var(--dusk)', text: a.next_step }) : '');
        setOrb(a.score >= 70 ? 'happy' : 'idle', 2500);
      } catch (e) { setOrb(restingState()); throw e; }
    }) });
    detail.replaceChildren(h('h3', { text: `${course.title} · ${course.progress_percent}%` }), h('p', { style: 'color:var(--dusk)', text: course.goal }),
      h('div', { class: 'rows' }, course.lessons.map(l => h('div', { class: 'row' }, h('span', { class: 'lamp ' + (l.completed ? 'active' : '') }), h('span', { class: 't', text: `${l.position}. ${l.title}` }),
        h('div', { class: 'acts' }, h('button', { class: 'btn', type: 'button', text: 'Practise', onclick: () => { lesson = l; answer.value = ''; feedback.replaceChildren(); submit.disabled = false; prompt.textContent = l.prompt + (l.hints && l.hints.length ? '  Hints: ' + l.hints.join(' · ') : ''); answer.focus(); } })),
        h('span', { class: 'm', text: l.completed ? 'Completed' : l.best_score ? `Best ${l.best_score}%` : 'Not tried' })))),
      h('div', { class: 'form' }, prompt, answer, h('div', {}, submit)), feedback);
  }
  if (app.course && courses.some(c => c.id === app.course)) showCourse(app.course);
}

// ---------- experiences (inside missions) ----------
async function drawExperiences(box) {
  box.replaceChildren(h('h3', { style: 'margin-top:30px', text: 'What GENESIS has learned from missions' }),
    h('p', { style: 'color:var(--dusk);margin:0 0 10px', text: 'Every task attempt is kept as evidence. Reviewing one does not make it true; it only marks that you looked at it.' }));
  let items = [];
  try { items = (await api('/api/experiences?limit=50')).experiences; } catch (e) { box.append(empty('Could not load', e.message)); return; }
  if (!items.length) { box.append(empty('No attempts recorded', 'Run a mission step and its result is captured here.')); return; }
  const rows = h('div', { class: 'rows' });
  for (const x of items) {
    const more = h('div', { class: 'more' }); more.hidden = true;
    const setStatus = (label, status, cls) => h('button', { class: 'btn ' + cls, type: 'button', text: label, onclick: e => guard(e.currentTarget, async () => { await api('/api/experiences/' + x.id, { method: 'PATCH', body: { status } }); drawExperiences(box); }) });
    const acts = h('div', { class: 'acts' }, h('button', { class: 'btn', type: 'button', text: 'Evidence', onclick: async () => {
      if (!more.hidden) { more.hidden = true; return; }
      const { experience: e } = await api('/api/experiences/' + x.id);
      more.replaceChildren(...[['Objective', e.objective], ['Observer summary', e.observer_summary]].filter(p => p[1]).map(([k, v]) => h('p', { style: 'margin:8px 0 0' }, h('b', { text: k + ': ' }), v)), h('pre', { class: 'pagetext', text: e.result || '' }));
      more.hidden = false;
    } }));
    if (x.status === 'captured') acts.append(setStatus('Mark reviewed', 'reviewed', 'primary'));
    if (x.status !== 'archived') acts.append(setStatus('Archive', 'archived', ''));
    rows.append(h('div', { class: 'row' }, h('span', { class: 'lamp ' + (x.outcome === 'completed' ? 'active' : x.outcome === 'failed' ? 'bad' : 'pending') }), h('span', { class: 't', text: x.title }), acts,
      h('span', { class: 'm' }, h('span', { class: 'pill', text: x.outcome }), h('span', { class: 'pill', text: x.status }), ago(x.created_at)), more));
  }
  box.append(rows);
}

async function refreshModelChip() {
  try {
    const s = await api('/api/status');
    app.status = s;
    const on = s.model_runtimes.filter(r => r.available);
    $('#model-led').classList.toggle('on', on.length > 0);
    $('#model-text').textContent = on.length ? on.map(r => r.provider).join(', ') + ' online' : 'No model running';
  } catch { $('#model-text').textContent = 'Offline'; }
}

// ---------- theme ----------
function toggleTheme() {
  const dark = matchMedia('(prefers-color-scheme: dark)').matches;
  const cur = root.dataset.theme || (dark ? 'dark' : 'light');
  const next = cur === 'dark' ? 'light' : 'dark';
  root.dataset.theme = next;
  store.setItem('genesis-theme', next);
}

// ---------- boot ----------
function boot() {
  const saved = store.getItem('genesis-theme');
  if (saved) root.dataset.theme = saved;
  setOrb('idle');
  $('#logo').append(orbSVG()); $('#head-orb').append(orbSVG()); $('#hero-orb').append(orbSVG());
  $('#head-orb').firstChild.style.cssText = 'width:36px;height:36px';
  $('#logo').firstChild.style.cssText = 'width:44px;height:44px';
  for (const b of $$('.rail-btn[data-view]')) b.addEventListener('click', () => go(b.dataset.view));
  $('#more-btn').addEventListener('click', openPalette);
  $('#title-btn').addEventListener('click', openConversations);
  $('#new-chat-btn').addEventListener('click', newConversation);
  $('#research-btn').addEventListener('click', () => { app.libTab = 'research'; go('library'); });
  $('#palette-btn').addEventListener('click', openPalette);
  $('#theme-btn').addEventListener('click', toggleTheme);
  $('#inspector-btn').addEventListener('click', () => openInspector());
  $('#overlay').addEventListener('mousedown', e => { if (e.target.id === 'overlay') closeSheet(); });
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); $('#overlay').hidden ? openPalette() : closeSheet(); }
    else if (e.key === 'Escape' && !$('#overlay').hidden) closeSheet();
  });
  initComposer();
  Promise.all([loadSessions(), refreshApprovals(), refreshModelChip()]).then(() => {
    const target = (location.hash || '#chat').slice(1);
    go(VIEWS[target] ? target : 'chat');
    if (app.sessions.length && !app.activeId) openSession(app.sessions[0].id).catch(() => {});
  });
  setInterval(() => { if (!document.hidden) { refreshApprovals(); refreshModelChip(); } }, 10000);
}
boot();
})();
