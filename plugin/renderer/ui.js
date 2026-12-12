// Shared UI helpers: DOM builder, API wrapper, job polling, canvas previews.
'use strict';

// Dev fallback: when opened outside Resolve (browser), talk to the backend directly.
if (!window.ae) {
  const qs = new URLSearchParams(location.search);
  const port = qs.get('port') || 47615;
  const token = qs.get('token') || '';
  window.ae = {
    api: async (method, path, body) => {
      try {
        const r = await fetch(`http://127.0.0.1:${port}${path}`, { method, headers: Object.assign(
          { 'X-AutoEdit-Token': token }, body ? { 'Content-Type': 'application/json' } : {}),
          body: body ? JSON.stringify(body) : undefined });
        return { status: r.status, data: await r.json() };
      } catch (e) { return { status: 0, data: { error: { message: 'Backend nicht erreichbar', detail: String(e) } } }; }
    },
    backendState: async () => ({ ready: true, log: '' }), restartBackend: async () => true,
    resolveInfo: async () => null, pickFiles: async () => (prompt('Dateipfade (durch ; getrennt)') || '').split(';').filter(Boolean),
    pickFolder: async () => prompt('Ordnerpfad') || null, openExternal: async (u) => window.open(u),
    showItem: async () => null, copy: async (t) => navigator.clipboard && navigator.clipboard.writeText(t), on: () => null,
  };
}

const ICONS = {
  dashboard: 'M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z',
  cut: 'M6 6m-3 0a3 3 0 1 0 6 0a3 3 0 1 0 -6 0M6 18m-3 0a3 3 0 1 0 6 0a3 3 0 1 0 -6 0M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12',
  drone: 'M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0M5 5m-2.5 0a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0M19 5m-2.5 0a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0M5 19m-2.5 0a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0M19 19m-2.5 0a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0M7 7l3 3M17 7l-3 3M7 17l3-3M17 17l-3-3',
  mic: 'M12 2a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3zM19 10v1a7 7 0 0 1-14 0v-1M12 18v4M8 22h8',
  youtube: 'M2 7a3 3 0 0 1 3-3h14a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3zM10 9l5 3-5 3z',
  reel: 'M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM10 9l5 3-5 3z',
  music: 'M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0a3 3 0 1 1 6 0M21 16a3 3 0 1 1-6 0a3 3 0 1 1 6 0',
  subs: 'M3 5h18v14H3zM7 11h4M13 11h4M7 15h8',
  export: 'M12 3v12M7 8l5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
  settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-2.7 1.1V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-2.7-1.1l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.6 1.6 0 0 0 3 15H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.1-2.7l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.6 1.6 0 0 0 9.7 4V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 2.7 1.1l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0 1.1 2.7H21a2 2 0 1 1 0 4h-.1z',
};

function icon(name) {
  return `<svg viewBox="0 0 24 24"><path d="${ICONS[name] || ''}"/></svg>`;
}

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') el.className = v;
    else if (k === 'html') el.innerHTML = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function esc(s) { return String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
function fmtTime(t) { t = Math.max(0, t || 0); const m = Math.floor(t / 60); const s = (t - m * 60).toFixed(1); return `${m}:${s.padStart(4, '0')}`; }
function base(p) { return String(p || '').split(/[\\/]/).pop(); }

function toast(text, ms = 3500) {
  const t = document.getElementById('toast');
  t.textContent = text; t.classList.remove('hidden');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add('hidden'), ms);
}

function errorBox(err) {
  const e = (err && err.error) || err || {};
  return h('div', { class: 'msg err' }, h('b', {}, e.message || 'Fehler'),
    e.hint ? h('small', {}, 'Lösung: ' + e.hint) : null,
    e.detail ? h('details', {}, h('summary', {}, 'Details'), h('pre', { class: 'log' }, e.detail)) : null);
}

async function api(method, path, body) {
  const r = await window.ae.api(method, path, body);
  if (!r || r.status !== 200 || (r.data && r.data.error && !r.data.id)) {
    const err = (r && r.data && r.data.error) || { message: 'Unbekannter Fehler' };
    throw err;
  }
  return r.data;
}

// Poll a background job; calls onUpdate(job) until done/error. Returns final job.
async function pollJob(job, onUpdate) {
  let j = job;
  while (j.status === 'running') {
    onUpdate && onUpdate(j);
    await new Promise((r) => setTimeout(r, 700));
    j = await api('GET', `/api/jobs/${job.id}`);
  }
  onUpdate && onUpdate(j);
  if (j.status === 'error') throw j.error;
  return j;
}

function progressBox() {
  const bar = h('div'); const txt = h('div', { class: 'muted' }, 'Startet…');
  const box = h('div', { class: 'card' }, h('div', { class: 'progress' }, bar), txt);
  const stages = { analyse: 'KI-Videoanalyse', transkription: 'Transkription', sprecher: 'Sprechererkennung',
    musik: 'Musik', planung: 'Schnittplanung', assets: 'Audio & Untertitel', timeline: 'Resolve-Timeline' };
  box.update = (j) => {
    bar.style.width = `${Math.round((j.progress || 0) * 100)}%`;
    txt.textContent = `${stages[j.stage] || j.stage || ''} · ${Math.round((j.progress || 0) * 100)}% · ${j.message || ''} (${j.elapsed || 0}s)`;
  };
  return box;
}

// ------------------------------------------------------------------ canvases
const TRACK_COLORS = { video1: '#3f73c8', video2: '#2e9c9c', video3: '#c87f3f', video4: '#b8b84a',
  audio1: '#4caf6a', audio2: '#3f9a5c', audio3: '#9a62d6', audio4: '#c0a040' };

function drawPlan(canvas, plan) {
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth || 900; const rows = ['video4', 'video3', 'video2', 'video1', 'audio1', 'audio2', 'audio3', 'audio4'];
  const used = rows.filter((r) => plan.clips.some((c) => `${c.track_type}${c.track}` === r) || r === 'video1');
  const rowH = 26; const top = 18; const H = top + used.length * rowH + 22;
  canvas.width = W * dpr; canvas.height = H * dpr; canvas.style.height = `${H}px`;
  const g = canvas.getContext('2d'); g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
  const L = 70; const dur = Math.max(plan.duration || 1, 1); const x = (t) => L + (t / dur) * (W - L - 8);
  g.font = '11px Segoe UI, sans-serif'; g.fillStyle = '#8b8b95';
  for (let t = 0; t <= dur; t += dur > 300 ? 60 : dur > 60 ? 10 : 5) { g.fillText(fmtTime(t), x(t) + 2, 11); g.fillRect(x(t), 13, 1, H - 13); }
  used.forEach((r, i) => {
    const y = top + i * rowH;
    g.fillStyle = '#8b8b95'; g.fillText(r.replace('video', 'V').replace('audio', 'A'), 8, y + 16);
    g.fillStyle = '#1e1e22'; g.fillRect(L, y + 2, W - L - 8, rowH - 4);
    plan.clips.filter((c) => `${c.track_type}${c.track}` === r).forEach((c) => {
      const d = (c.src_out - c.src_in) / (c.speed || 1);
      g.fillStyle = TRACK_COLORS[r] || '#666'; g.globalAlpha = c.speed !== 1 ? 0.65 : 1;
      g.fillRect(x(c.record), y + 3, Math.max(1.5, x(c.record + d) - x(c.record) - 1), rowH - 6); g.globalAlpha = 1;
      if (c.transition_in) { g.fillStyle = '#fff'; g.fillRect(x(c.record) - 1, y + 3, 2, rowH - 6); }
    });
  });
  (plan.markers || []).forEach((m) => {
    const col = { Red: '#e05555', Blue: '#3f8ae0', Purple: '#9a62d6', Yellow: '#e0c040', Orange: '#e08a30', Cyan: '#40c0d0' }[m.color] || '#aaa';
    g.fillStyle = col; const mx = x(m.time);
    if (m.name === 'Takt') g.fillRect(mx, H - 14, 1, 8); else { g.fillRect(mx - 3, H - 16, 6, 6); }
  });
}

function drawBeats(canvas, ma, viewStart = 0, viewEnd = null) {
  const dpr = window.devicePixelRatio || 1; const W = canvas.clientWidth || 900; const H = 150;
  canvas.width = W * dpr; canvas.height = H * dpr; canvas.style.height = `${H}px`;
  const g = canvas.getContext('2d'); g.scale(dpr, dpr);
  const end = viewEnd || ma.duration; const x = (t) => ((t - viewStart) / (end - viewStart)) * W;
  // sections
  const secCol = { intro: '#2a3340', build: '#3a3420', drop: '#4a2323', chorus: '#40263a', break: '#203a30', verse: '#26262c', outro: '#2a3340' };
  (ma.sections || []).forEach((s) => { g.fillStyle = secCol[s.label] || '#26262c'; g.fillRect(x(s.start), 0, x(s.end) - x(s.start), H);
    g.fillStyle = '#9a9aa5'; g.font = '11px Segoe UI'; g.fillText(s.label, x(s.start) + 4, 13); });
  // energy curve
  g.strokeStyle = '#e0a526'; g.lineWidth = 1.5; g.beginPath();
  (ma.energy_times || []).forEach((t, i) => { const y = H - 20 - ma.energy_curve[i] * (H - 45); if (i) g.lineTo(x(t), y); else g.moveTo(x(t), y); });
  g.stroke();
  // beats / downbeats / drops
  (ma.beats || []).forEach((b, i) => { g.fillStyle = '#5a5a66'; const s = (ma.beat_strength || [])[i] || 0.5; g.fillRect(x(b), H - 6 - 10 * s, 1, 10 * s + 6); });
  (ma.downbeats || []).forEach((b) => { g.fillStyle = '#3f8ae0'; g.fillRect(x(b), H - 22, 2, 22); });
  (ma.drops || []).forEach((b) => { g.fillStyle = '#e05555'; g.fillRect(x(b) - 1, 0, 3, H); g.fillText('DROP', x(b) + 4, 26); });
  if (ma.climax) { g.fillStyle = '#f0c050'; g.fillText('★ Höhepunkt', x(ma.climax) + 4, 40); g.fillRect(x(ma.climax), 30, 1, H - 30); }
}

// Media picker: Resolve media pool list + file dialog
function mediaPicker(state, opts = {}) {
  state.files = state.files || [];
  const list = h('div', { class: 'list' });
  const render = () => {
    list.innerHTML = '';
    if (!state.files.length) list.append(h('div', { class: 'it muted' }, 'Keine Medien ausgewählt.'));
    state.files.forEach((f, i) => list.append(h('div', { class: 'it' }, h('span', { class: 'grow', title: f }, base(f)),
      h('button', { class: 'small ghost', onclick: () => { state.files.splice(i, 1); render(); } }, '✕'))));
  };
  const addFiles = async () => {
    const fs = await window.ae.pickFiles({ filters: [{ name: opts.audio ? 'Audio' : 'Medien', extensions: opts.audio ? ['wav', 'mp3', 'm4a', 'aac', 'flac', 'aif', 'aiff'] : ['mp4', 'mov', 'mxf', 'mkv', 'm4v', 'mts', 'avi', 'wav', 'mp3', 'm4a', 'braw', 'jpg', 'jpeg', 'png', 'heic', 'heif', 'tif', 'tiff', 'webp'] }] });
    state.files.push(...fs.filter((f) => !state.files.includes(f))); render();
  };
  const fromPool = async () => {
    try {
      const p = await api('GET', '/api/project');
      const items = opts.audio ? p.audios : p.videos;
      const add = items.map((v) => v.path).filter(Boolean);
      state.files.push(...add.filter((f) => !state.files.includes(f))); render();
      toast(`${add.length} Clips aus dem Media Pool übernommen`);
    } catch (e) { toast(e.message || 'Resolve nicht verbunden'); }
  };
  render();
  return h('div', {}, h('div', { class: 'row' }, h('button', { onclick: addFiles }, '+ Dateien'),
    opts.single ? null : h('button', { onclick: fromPool }, 'Aus Media Pool')), h('div', { style: { height: '8px' } }), list);
}
