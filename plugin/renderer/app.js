// AutoEdit AI – views
'use strict';

const VIEWS = [
  ['dashboard', 'Dashboard', 'dashboard'], ['autocut', 'Auto Cut', 'cut'], ['drone', 'Drone Editor', 'drone'],
  ['interview', 'Interview Editor', 'mic'], ['youtube', 'YouTube Editor', 'youtube'], ['reels', 'Reels & Shorts', 'reel'],
  ['music', 'Music & Beat Sync', 'music'], ['subs', 'Transkription & Untertitel', 'subs'],
  ['export', 'Export & Render', 'export'], ['settings', 'Einstellungen', 'settings'],
];
const S = { profiles: [], settings: null, lastJob: null, lastTimeline: null, transcript: null, project: null };
const view = () => document.getElementById('view');

function setTitle(t, sub) { document.getElementById('title').textContent = t; document.getElementById('subtitle').textContent = sub || ''; }

function buildNav() {
  const nav = document.getElementById('nav');
  VIEWS.forEach(([id, label, ic]) => {
    const a = h('a', { 'data-id': id, onclick: () => go(id) });
    a.innerHTML = icon(ic) + `<span>${esc(label)}</span>`;
    nav.append(a);
  });
}

function go(id) {
  document.querySelectorAll('nav a').forEach((a) => a.classList.toggle('active', a.dataset.id === id));
  view().innerHTML = '';
  ({ dashboard: Dashboard, autocut: () => Workflow('autocut'), drone: () => Workflow('drone'), interview: Interview,
     youtube: () => Workflow('youtube'), reels: () => Workflow('reels'), music: Music, subs: Subtitles,
     export: Export, settings: Settings })[id]();
}

// ------------------------------------------------------------------ dashboard
async function Dashboard() {
  setTitle('Dashboard', 'Aktuelles Projekt, Medien und Analysestatus');
  const v = view();
  const stats = h('div', { class: 'grid g4' });
  const info = h('div', { class: 'card' }, h('div', { class: 'muted' }, 'Lade Projekt…'));
  v.append(stats, h('div', { style: { height: '14px' } }), h('div', { class: 'grid g2' }, info, recentCard(), jobsCard(), quickStart()));
  try {
    const p = await api('GET', '/api/project'); S.project = p;
    const stat = (label, val) => h('div', { class: 'card stat' }, h('span', {}, label), h('b', {}, val));
    stats.append(stat('Projekt', p.project), stat('Videodateien', p.video_count), stat('Audiodateien', p.audio_count),
      stat('Gesamtdauer Material', fmtTime(p.total_duration)));
    info.innerHTML = '';
    info.append(h('h2', {}, `Media Pool – ${p.project}`), h('div', { class: 'muted' }, `${p.resolve.product} ${p.resolve.version} · Timeline: ${p.timeline || '–'} · ${p.timeline_count} Timelines`),
      h('div', { class: 'list', style: { marginTop: '8px' } }, ...p.videos.slice(0, 200).map((m) => h('div', { class: 'it' },
        h('span', { class: 'grow', title: m.path }, m.name), h('span', { class: 'tag' }, m.resolution || ''), h('span', { class: 'tag' }, fmtTime(m.duration))))));
    analysisCard(p, info);
  } catch (e) {
    info.innerHTML = ''; info.append(errorBox(e));
    const quick = await window.ae.resolveInfo();
    if (quick) info.append(h('div', { class: 'muted' }, `Resolve meldet: ${quick.product} ${quick.version}, Projekt ${quick.project || '–'}`));
  }
}

function analysisCard(p, parent) {
  const box = h('div', {});
  const btn = h('button', { class: 'primary', onclick: async () => {
    btn.disabled = true; const pb = progressBox(); box.innerHTML = ''; box.append(pb);
    try {
      const job = await pollJob(await api('POST', '/api/analyze', { files: p.videos.map((x) => x.path).filter(Boolean) }), pb.update);
      box.innerHTML = '';
      const shots = job.result.flatMap((a) => a.shots);
      const by = (k) => shots.reduce((m, s) => ((m[s[k]] = (m[s[k]] || 0) + 1), m), {});
      const persons = job.result.reduce((n, a) => n + a.shots.filter((s) => s.faces || s.persons).length, 0);
      box.append(h('div', { class: 'msg ok' }, `${shots.length} Szenen in ${job.result.length} Dateien · ${shots.filter((s) => !s.usable).length} unbrauchbar · ${persons} Szenen mit Personen`),
        h('div', { class: 'row' }, ...Object.entries(by('type')).map(([k, n]) => h('span', { class: 'tag auto' }, `${k}: ${n}`))),
        shotTable(shots));
    } catch (e) { box.innerHTML = ''; box.append(errorBox(e)); }
    btn.disabled = false;
  } }, 'Medien analysieren');
  parent.append(h('h3', {}, 'KI-Analyse'), btn, box);
}

function shotTable(shots) {
  return h('div', { class: 'list', style: { maxHeight: '320px', marginTop: '8px' } }, h('table', {},
    h('tr', {}, ...['Szene', 'Typ', 'Bewegung', 'Einstellung', 'Score', 'Status'].map((t) => h('th', {}, t))),
    ...shots.map((s) => h('tr', {}, h('td', { title: s.description }, `${s.id} (${fmtTime(s.start)}–${fmtTime(s.end)})`), h('td', {}, s.type),
      h('td', {}, s.drone || s.motion), h('td', {}, s.framing), h('td', {}, (s.score || 0).toFixed(2)),
      h('td', {}, s.usable && !s.duplicate_of ? h('span', { class: 'tag ok' }, 'gut') : h('span', { class: 'tag bad' }, s.reject || 'Duplikat'))))));
}

function recentCard() {
  const c = h('div', { class: 'card' }, h('h2', {}, 'Letzte Projekte'));
  const rec = (S.settings && S.settings.recent_projects) || [];
  c.append(rec.length ? h('div', { class: 'list' }, ...rec.map((r) => h('div', { class: 'it' }, h('span', { class: 'grow' }, r.name),
    h('span', { class: 'tag' }, r.profile), h('span', { class: 'muted' }, r.time)))) : h('div', { class: 'muted' }, 'Noch keine Projekte.'));
  return c;
}

function jobsCard() {
  const c = h('div', { class: 'card' }, h('h2', {}, 'Analysefortschritt / Aufträge'));
  api('GET', '/api/jobs').then((jobs) => {
    if (!jobs.length) c.append(h('div', { class: 'muted' }, 'Keine laufenden Aufträge.'));
    jobs.slice(-6).reverse().forEach((j) => c.append(h('div', { class: 'it row' }, h('span', {}, j.kind), h('span', { class: 'tag' }, j.status),
      h('span', { class: 'muted' }, `${Math.round(j.progress * 100)}% ${j.message || ''}`))));
  }).catch(() => null);
  return c;
}

function quickStart() {
  const sel = h('select', {}, ...S.profiles.map((p) => h('option', { value: p.id }, p.label)));
  return h('div', { class: 'card' }, h('h2', {}, 'Projekt starten'), h('label', {}, 'Schnittprofil'), sel,
    h('div', { style: { height: '10px' } }), h('button', { class: 'primary', onclick: () => {
      const p = S.profiles.find((x) => x.id === sel.value);
      const map = { drone: 'drone', interview: 'interview', youtube: 'youtube', reels: 'reels' };
      S.preselect = sel.value; go(map[p.mode] || 'autocut');
    } }, 'Weiter →'));
}

// ------------------------------------------------------------------ generic workflow (Auto Cut / Drone / YouTube / Reels)
const WF = {
  autocut: { title: 'Auto Cut', sub: 'Material analysieren, beste Szenen wählen und auf die Musik schneiden', modes: ['montage', 'drone'], def: 'auto_cut' },
  drone: { title: 'Drone Editor', sub: 'Flugbewegungen erkennen, vollständig wirken lassen, Speed-Ramps auf Beats', modes: ['drone'], def: 'cinematic_drone' },
  youtube: { title: 'YouTube Editor', sub: 'Storytelling: Einstieg, Hauptteil mit B-Roll, Höhepunkt, Abschluss', modes: ['youtube'], def: 'youtube' },
  reels: { title: 'Reels & Shorts', sub: '9:16 mit Reframing, Highlights, dynamischen Untertiteln und Beat-Sync', modes: ['reels'], def: 'instagram_reel' },
};

function Workflow(kind) {
  const cfg = WF[kind]; setTitle(cfg.title, cfg.sub);
  const st = { files: [] };
  const profs = S.profiles.filter((p) => cfg.modes.includes(p.mode));
  const pre = S.preselect && profs.some((p) => p.id === S.preselect) ? S.preselect : cfg.def; S.preselect = null;
  const profile = h('select', {}, ...profs.map((p) => h('option', { value: p.id, selected: p.id === pre }, p.label)));
  const desc = h('textarea', { placeholder: kind === 'reels' ? 'z. B. Erstelle aus diesem Video drei Instagram-Reels mit dynamischen Untertiteln.' : 'z. B. Erstelle ein cineastisches Drohnenvideo von ungefähr 60 Sekunden mit emotionalem Aufbau.' });
  const dur = h('input', { type: 'number', min: 0, step: 5, placeholder: 'aus Profil' });
  const count = h('input', { type: 'number', min: 1, max: 10, value: kind === 'reels' ? 3 : 1 });
  const musicMode = h('select', {}, h('option', { value: 'auto' }, 'Automatisch (Bibliothek / Media Pool)'),
    h('option', { value: 'file' }, 'Bestimmte Datei'), h('option', { value: 'none' }, 'Ohne Musik'));
  const mst = { files: [] }; const musicPick = mediaPicker(mst, { audio: true, single: true }); musicPick.classList.add('hidden');
  musicMode.onchange = () => musicPick.classList.toggle('hidden', musicMode.value !== 'file');
  const build = h('input', { type: 'checkbox', checked: true });
  const result = h('div');
  const start = h('button', { class: 'primary', onclick: async () => {
    if (!st.files.length) return toast('Bitte zuerst Medien auswählen.');
    start.disabled = true; result.innerHTML = '';
    const pb = progressBox(); result.append(pb);
    const body = { files: st.files, profile: profile.value, description: desc.value, build_timeline: build.checked,
      music: musicMode.value === 'file' ? (mst.files[0] || 'auto') : musicMode.value };
    if (dur.value) body.target_duration = Number(dur.value);
    if (kind === 'reels') body.clip_count = Number(count.value || 1);
    try {
      const job = await pollJob(await api('POST', '/api/jobs', body), pb.update);
      result.innerHTML = ''; showResult(result, job.result, body);
    } catch (e) { result.innerHTML = ''; result.append(errorBox(e)); }
    start.disabled = false;
  } }, '▶ Analyse & Schnitt starten');
  view().append(h('div', { class: 'grid g2' },
    h('div', { class: 'card' }, h('h2', {}, '1. Material'), mediaPicker(st)),
    h('div', { class: 'card' }, h('h2', {}, '2. Profil & Anweisung'), h('label', {}, 'Schnittprofil'), profile,
      h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Ziellänge (Sekunden)'), dur),
        kind === 'reels' ? h('div', {}, h('label', {}, 'Anzahl Clips'), count) : null),
      h('label', {}, 'Freitext-Anweisung (optional)'), desc,
      h('label', {}, 'Musik'), musicMode, musicPick,
      h('label', { class: 'check' }, build, 'Timeline direkt in Resolve erstellen'),
      h('div', { style: { height: '8px' } }), start)),
  h('div', { style: { height: '14px' } }), result);
}

function showResult(box, r, body) {
  (r.warnings || []).forEach((w) => box.append(h('div', { class: 'msg warn' }, w)));
  if (r.needs_music_confirmation || (r.music_brief && r.music_brief.text)) box.append(musicBriefCard(r, body, box));
  r.plans.forEach((p) => {
    const files = (r.files || {})[p.name] || {};
    const tl = (r.timelines || []).find((t) => t && t.timeline && t.timeline.startsWith(p.name));
    const cv = h('canvas');
    const logEl = h('div', { class: 'log hidden' }, (p.log || []).join('\n'));
    const actions = h('div', { class: 'row' });
    if (!tl) actions.append(h('button', { class: 'primary auto', onclick: async (ev) => {
      ev.target.disabled = true;
      try { const info = await api('POST', '/api/build', { plan_path: files.plan, fcpxml: null, srt: files.srt });
        toast(`Timeline erstellt: ${info.timeline}`); S.lastTimeline = info.timeline;
      } catch (e) { box.append(errorBox(e)); } ev.target.disabled = false; } }, 'Timeline in Resolve erstellen'));
    if (tl) S.lastTimeline = tl.timeline;
    if (Object.keys(p.color_suggestions || {}).length) actions.append(h('button', { class: 'auto', onclick: async () => {
      try { const x = await api('POST', '/api/color/apply', { plan_path: files.plan, timeline: (tl && tl.timeline) || S.lastTimeline });
        toast(`Farbvorschläge auf ${x.applied} Clips angewendet (CDL, nicht destruktiv)`); } catch (e) { box.append(errorBox(e)); } } },
      `Farbvorschläge anwenden (${Object.keys(p.color_suggestions).length})`));
    if (files.fcpxml) actions.append(h('button', { class: 'auto', onclick: () => window.ae.showItem(files.fcpxml) }, 'FCPXML anzeigen'));
    actions.append(h('button', { class: 'auto ghost', onclick: () => logEl.classList.toggle('hidden') }, 'Schnittentscheidungen'),
      h('button', { class: 'auto ghost', onclick: () => { S.exportTimeline = (tl && tl.timeline) || S.lastTimeline; go('export'); } }, 'Exportieren →'));
    box.append(h('div', { class: 'card', style: { marginBottom: '12px' } },
      h('h2', {}, `${p.name} · ${fmtTime(p.duration)} · ${p.clips.filter((c) => c.track_type === 'video').length} Videoclips`),
      tl ? h('div', { class: 'msg ok' }, `Resolve-Timeline „${tl.timeline}“ erstellt (${tl.items} Elemente, Modus ${tl.mode}). Backup: ${base(tl.backup) || '–'}`) : null,
      h('div', { class: 'legend' }, ...[['V1 Haupt', '#3f73c8'], ['V2 B-Roll', '#2e9c9c'], ['V4 Captions', '#b8b84a'], ['A2 Sprache', '#3f9a5c'], ['A3 Musik', '#9a62d6'], ['Takt', '#3f8ae0'], ['Drop', '#e05555']]
        .map(([t, c]) => h('span', {}, h('i', { style: { background: c } }), t))),
      cv, h('div', { style: { height: '8px' } }), actions, logEl));
    requestAnimationFrame(() => drawPlan(cv, p));
  });
  if (r.music_analysis) {
    const cv = h('canvas');
    box.append(h('div', { class: 'card' }, h('h2', {}, `Musik: ${base(r.music_analysis.path)} · ${r.music_analysis.bpm} BPM · ${r.music_analysis.key}`), cv));
    requestAnimationFrame(() => drawBeats(cv, r.music_analysis));
  }
}

function musicBriefCard(r, body, box) {
  const b = r.music_brief || {};
  const c = h('div', { class: 'card', style: { marginBottom: '12px' } }, h('h2', {}, 'Musikauswahl'));
  if (r.music_candidates && r.music_candidates.length) {
    c.append(h('div', { class: 'list' }, ...r.music_candidates.map((t) => h('div', { class: 'it' },
      h('span', { class: 'grow', title: t.path }, `${t.title}${t.artist ? ' – ' + t.artist : ''}`), h('span', { class: 'tag' }, t.source),
      h('span', { class: 'tag' }, `${Math.round(t.bpm)} BPM`), h('span', { class: 'tag' }, `${(t.score * 100).toFixed(0)}%`),
      h('button', { class: 'small', onclick: () => rerun(box, Object.assign({}, body, { music: t.path })) }, 'Verwenden')))));
  }
  c.append(h('h3', {}, 'Epidemic-Sound-Suche'), h('div', { class: 'log' }, b.text || ''), h('div', { class: 'muted', style: { whiteSpace: 'pre-line', margin: '6px 0' } }, b.instructions || ''),
    h('div', { class: 'row' }, h('button', { class: 'auto', onclick: () => { window.ae.copy(b.query); toast('Suchbegriff kopiert'); } }, 'Suchbegriff kopieren'),
      h('button', { class: 'auto', onclick: () => window.ae.openExternal(b.web_url) }, 'Auf epidemicsound.com suchen'),
      h('button', { class: 'auto primary', onclick: () => rerun(box, Object.assign({}, body, { music: 'auto' })) }, 'Musik neu einlesen & neu schneiden')));
  return c;
}

async function rerun(box, body) {
  box.innerHTML = ''; const pb = progressBox(); box.append(pb);
  try { const job = await pollJob(await api('POST', '/api/jobs', body), pb.update); box.innerHTML = ''; showResult(box, job.result, body); }
  catch (e) { box.innerHTML = ''; box.append(errorBox(e)); }
}

// ------------------------------------------------------------------ interview (text based editing)
function Interview() {
  setTitle('Interview Editor', 'Wortgetreue (schweizerdeutsche) Transkription, textbasierter Schnitt, Pausen & Versprecher');
  const st = { files: [] };
  const dialect = h('select', {}, ...[['ch', 'Schweizerdeutsch (allgemein)'], ['basel', 'Baseldeutsch'], ['bern', 'Berndeutsch'], ['zuerich', 'Zürideutsch'],
    ['luzern', 'Luzernerdeutsch'], ['stgallen', 'St. Galler Dialekt'], ['de', 'Hochdeutsch']].map(([v, l]) => h('option', { value: v }, l)));
  const speakers = h('input', { type: 'number', min: 1, max: 6, placeholder: 'auto' });
  const vocab = h('input', { placeholder: 'Eigennamen / Fachwörter, durch Komma getrennt' });
  const out = h('div');
  const go_ = h('button', { class: 'primary', onclick: async () => {
    if (!st.files.length) return toast('Interview-Datei wählen');
    go_.disabled = true; out.innerHTML = ''; const pb = progressBox(); out.append(pb);
    try {
      const job = await pollJob(await api('POST', '/api/transcribe', { path: st.files[0], dialect: dialect.value,
        n_speakers: speakers.value ? Number(speakers.value) : null, vocabulary: vocab.value ? vocab.value.split(',').map((s) => s.trim()) : null }), pb.update);
      out.innerHTML = ''; transcriptEditor(out, st.files[0], job.result, { mode: 'interview' });
    } catch (e) { out.innerHTML = ''; out.append(errorBox(e)); }
    go_.disabled = false;
  } }, '▶ Transkribieren & analysieren');
  view().append(h('div', { class: 'grid g2' }, h('div', { class: 'card' }, h('h2', {}, 'Interview-Video'), mediaPicker(st, { single: true })),
    h('div', { class: 'card' }, h('h2', {}, 'Spracherkennung'), h('label', {}, 'Dialekt'), dialect, h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Anzahl Sprecher'), speakers)),
      h('label', {}, 'Vokabular'), vocab, h('div', { style: { height: '10px' } }), go_)), h('div', { style: { height: '14px' } }), out);
  if (S.pending) { st.files.push(S.pending.path); transcriptEditor(out, S.pending.path, S.pending.data, { mode: 'interview' }); S.pending = null; }
}

function transcriptEditor(box, path, data, opts) {
  const tr = data.transcript; S.transcript = tr;
  const words = tr.segments.flatMap((s) => s.words);
  const removed = new Set(); const restored = new Set();
  const autoIdx = new Set(); const pauseIssues = data.issues.filter((i) => i.kind === 'pause');
  data.issues.forEach((i) => { if (i.auto_remove && i.kind !== 'pause') i.word_indices.forEach((k) => autoIdx.add(k)); });
  const flag = {}; data.issues.forEach((i) => i.word_indices.forEach((k) => { flag[k] = i; }));
  const unc = words.filter((w) => w.uncertain).length;
  const stats = h('div', { class: 'row' }, h('span', { class: 'tag auto' }, `${words.length} Wörter`), h('span', { class: 'tag auto' }, `Sprecher: ${(tr.speakers || []).join(', ') || '–'}`),
    h('span', { class: 'tag warn auto' }, `${unc} unsichere Wörter`), h('span', { class: 'tag auto' }, `${pauseIssues.length} lange Pausen`),
    h('span', { class: 'tag auto' }, `${data.issues.filter((i) => ['stutter', 'repetition'].includes(i.kind)).length} Wiederholungen`),
    h('span', { class: 'tag auto' }, `${data.issues.filter((i) => i.kind === 'filler').length} Füllwörter`), h('span', { class: 'tag auto' }, `Modell: ${tr.model}`));
  const tx = h('div', { class: 'transcript' });
  let anchor = null; let k = 0;
  const isDel = (i) => removed.has(i) || (autoIdx.has(i) && !restored.has(i));
  tr.segments.forEach((seg) => {
    const p = h('div', { class: 'seg' }, seg.speaker ? h('span', { class: `spk ${seg.speaker}` }, seg.speaker) : null, h('span', { class: 'muted' }, fmtTime(seg.start) + ' '));
    seg.words.forEach((w) => {
      const i = k++;
      const prev = i > 0 ? words[i - 1] : null;
      if (prev && w.start - prev.end > 0.7) p.append(h('span', { class: 'pause del', title: 'Lange Pause – wird gekürzt' }, `⏸ ${(w.start - prev.end).toFixed(1)}s`));
      const f = flag[i];
      const cls = ['w', w.uncertain ? 'unc' : '', f && f.kind === 'filler' ? 'filler' : '', f && ['stutter', 'repetition'].includes(f.kind) ? 'rep' : '', isDel(i) ? 'del' : ''].join(' ');
      const span = h('span', { class: cls, title: `${fmtTime(w.start)}–${fmtTime(w.end)} · ${Math.round(w.probability * 100)}%${f ? ' · ' + f.reason : ''}`, 'data-i': i }, w.text);
      span.onclick = (ev) => {
        if (ev.shiftKey && anchor !== null) { const [a, b] = [Math.min(anchor, i), Math.max(anchor, i)]; for (let j = a; j <= b; j++) toggle(j, true); }
        else toggle(i); anchor = i; refresh();
      };
      span.ondblclick = () => { // manual correction of a single word (keeps timing)
        const t = prompt('Wort korrigieren (Originalschreibweise):', w.text);
        if (t !== null && t.trim()) { w.text = t.trim(); w.uncertain = false; span.textContent = w.text; saveBtn.disabled = false; }
      };
      p.append(span, ' ');
    });
    tx.append(p);
  });
  function toggle(i, forceDel) {
    if (autoIdx.has(i)) { if (restored.has(i) && !forceDel) restored.delete(i); else restored.add(i); return; }
    if (removed.has(i) && !forceDel) removed.delete(i); else removed.add(i);
  }
  function refresh() { tx.querySelectorAll('.w').forEach((s) => s.classList.toggle('del', isDel(Number(s.dataset.i)))); }
  const ranges = () => { const r = []; [...removed].sort((a, b) => a - b).forEach((i) => { const last = r[r.length - 1]; if (last && last[1] === i - 1) last[1] = i; else r.push([i, i]); }); return r; };
  const saveBtn = h('button', { disabled: true, onclick: async () => { await api('POST', '/api/transcript/save', { transcript: tr }); saveBtn.disabled = true; toast('Korrekturen gespeichert'); } }, 'Korrekturen speichern');
  const res = h('div');
  const buildBtn = h('button', { class: 'primary', onclick: async () => {
    buildBtn.disabled = true; res.innerHTML = ''; const pb = progressBox(); res.append(pb);
    try {
      const job = await pollJob(await api('POST', '/api/interview/edit', { path, transcript: tr, removed: ranges(), restored: [...restored], name: 'Interview' }), pb.update);
      res.innerHTML = '';
      const p = job.result.plan; const cv = h('canvas');
      (p.warnings || []).concat(job.result.warnings || []).forEach((w) => res.append(h('div', { class: 'msg warn' }, w)));
      res.append(h('div', { class: 'card' }, h('h2', {}, `Schnitt: ${fmtTime(p.duration)} (vorher ${fmtTime(words.length ? words[words.length - 1].end : 0)})`),
        job.result.timeline ? h('div', { class: 'msg ok' }, `Timeline „${job.result.timeline.timeline}“ erstellt.`) : h('div', { class: 'msg warn' }, 'Resolve nicht verbunden – FCPXML gespeichert.'), cv,
        h('div', { class: 'log' }, (p.log || []).join('\n'))));
      requestAnimationFrame(() => drawPlan(cv, p));
    } catch (e) { res.innerHTML = ''; res.append(errorBox(e)); }
    buildBtn.disabled = false;
  } }, '▶ Schnitt in Resolve erstellen');
  const srtBtn = h('button', { onclick: async () => {
    try { const x = await api('POST', '/api/subtitles/export', { transcript: tr, removed: ranges(), apply_cuts: true }); toast(`SRT gespeichert (${x.cues} Untertitel)`); window.ae.showItem(x.path); }
    catch (e) { res.append(errorBox(e)); } } }, 'Untertitel (SRT) exportieren');
  box.append(h('div', { class: 'card' }, h('h2', {}, 'Transkript – Klick = Wort entfernen/behalten, Shift+Klick = Bereich, Doppelklick = korrigieren'),
    stats, h('div', { class: 'muted', style: { margin: '6px 0' } }, 'Durchgestrichen = wird entfernt (nur Pausen, direkte Wiederholungen und – falls aktiviert – Füllwörter werden automatisch vorgeschlagen). Gepunktet = unsicher erkannt, bitte prüfen.'),
    tx, h('div', { style: { height: '10px' } }), h('div', { class: 'row' }, saveBtn, srtBtn, buildBtn)), h('div', { style: { height: '12px' } }), res);
}

// ------------------------------------------------------------------ music
function Music() {
  setTitle('Music & Beat Sync', 'BPM, Beats, Takte, Drops, Aufbau – und Musikauswahl inkl. Epidemic Sound');
  const st = { files: [] };
  const cv = h('canvas'); const info = h('div', { class: 'muted' });
  const anal = h('button', { class: 'primary', onclick: async () => {
    if (!st.files.length) return toast('Musikdatei wählen');
    anal.disabled = true; info.textContent = 'Analysiere…';
    try { const ma = await api('POST', '/api/music/analyze', { path: st.files[0] });
      info.innerHTML = `<b>${ma.bpm} BPM</b> · Tonart ${esc(ma.key)} · ${ma.beats.length} Beats · ${ma.downbeats.length} Takte · Drops: ${ma.drops.map(fmtTime).join(', ') || '–'} · Breaks: ${ma.breaks.map(fmtTime).join(', ') || '–'} · Höhepunkt ${fmtTime(ma.climax)} · Ende ${fmtTime(ma.end_time)}<br>Stimmung: ${Object.entries(ma.mood).map(([k, v]) => `${k} ${Math.round(v * 100)}%`).join(' · ')}`;
      drawBeats(cv, ma); } catch (e) { info.innerHTML = ''; info.append(errorBox(e)); }
    anal.disabled = false; } }, 'Beats analysieren');
  const prof = h('select', {}, ...S.profiles.map((p) => h('option', { value: p.id }, p.label)));
  const dur = h('input', { type: 'number', value: 60 }); const lib = h('div');
  const scan = h('button', { onclick: async () => {
    scan.disabled = true; lib.innerHTML = ''; const pb = progressBox(); lib.append(pb);
    try { const j = await pollJob(await api('POST', '/api/music/library', { profile: prof.value, duration: Number(dur.value) }), pb.update);
      lib.innerHTML = ''; const r = j.result;
      lib.append(r.tracks.length ? h('div', { class: 'list' }, ...r.tracks.map((t) => h('div', { class: 'it' }, h('span', { class: 'grow', title: t.path }, `${t.title}${t.artist ? ' – ' + t.artist : ''}`),
        h('span', { class: 'tag' }, t.source), h('span', { class: 'tag' }, `${Math.round(t.bpm)} BPM`), h('span', { class: 'tag' }, fmtTime(t.duration)), h('span', { class: 'tag ok' }, `${Math.round(t.score * 100)}%`),
        h('span', { class: 'muted' }, (t.reasons || []).join(', '))))) : h('div', { class: 'msg warn' }, 'Keine Musik in den Ordnern gefunden (Einstellungen > Musikordner).'),
      h('h3', {}, 'Suchbeschreibung für Epidemic Sound'), h('div', { class: 'log' }, r.brief.text),
      h('div', { class: 'row' }, h('button', { class: 'auto', onclick: () => { window.ae.copy(r.brief.query); toast('Kopiert'); } }, 'Suchbegriff kopieren'),
        h('button', { class: 'auto', onclick: () => window.ae.openExternal(r.brief.web_url) }, 'epidemicsound.com öffnen')));
    } catch (e) { lib.innerHTML = ''; lib.append(errorBox(e)); } scan.disabled = false; } }, 'Bibliothek durchsuchen & bewerten');
  view().append(h('div', { class: 'card' }, h('h2', {}, 'Beat-Indikator'), mediaPicker(st, { audio: true, single: true }), h('div', { style: { height: '8px' } }), anal,
    h('div', { style: { height: '10px' } }), cv, h('div', { class: 'legend', style: { marginTop: '6px' } }, h('span', {}, h('i', { style: { background: '#5a5a66' } }), 'Beat'),
      h('span', {}, h('i', { style: { background: '#3f8ae0' } }), 'Takt (Downbeat)'), h('span', {}, h('i', { style: { background: '#e05555' } }), 'Drop'), h('span', {}, h('i', { style: { background: '#e0a526' } }), 'Energie')), info),
  h('div', { style: { height: '14px' } }),
  h('div', { class: 'card' }, h('h2', {}, 'Intelligente Musikauswahl'), h('div', { class: 'muted' }, 'Bewertet lizenzierte lokale Musik (inkl. Epidemic-Sound-Downloads und Audio im Resolve Media Pool) nach Tempo, Stimmung, Energie, Länge und Struktur.'),
    h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Profil'), prof), h('div', {}, h('label', {}, 'Videolänge (s)'), dur)), h('div', { style: { height: '8px' } }), scan, h('div', { style: { height: '8px' } }), lib));
}

// ------------------------------------------------------------------ subtitles
function Subtitles() {
  setTitle('Transkription & Untertitel', 'Wortgenaue Zeitstempel, Originalschreibweise, Stil und Export');
  const style = Object.assign({}, S.settings.subtitle_style);
  const f = (k, el) => { el.value = style[k]; el.oninput = () => { style[k] = el.type === 'number' ? Number(el.value) : el.value; preview(); }; return el; };
  const mode = f('mode', h('select', {}, h('option', { value: 'classic' }, 'Klassisch (2 Zeilen)'), h('option', { value: 'social' }, 'Social (Wort-Highlighting)'), h('option', { value: 'dynamic' }, 'Dynamisch (kurze Phrasen)')));
  const font = f('font', h('input', {})); const size = f('size', h('input', { type: 'number', step: 0.005, min: 0.02, max: 0.15 }));
  const color = f('color', h('input', { type: 'color' })); const hl = f('highlight', h('input', { type: 'color' }));
  const bg = f('background', h('input', {})); const pos = f('position', h('select', {}, ...['bottom', 'center', 'top'].map((p) => h('option', { value: p }, p))));
  const anim = f('animation', h('select', {}, ...[['none', 'Keine'], ['highlight', 'Wort-Highlight'], ['pop', 'Pop (Wort vergrössert)']].map(([v, l]) => h('option', { value: v }, l))));
  const cv = h('canvas');
  function preview() {
    const W = cv.clientWidth || 600; const H = Math.round(W * 9 / 16); cv.width = W; cv.height = H; cv.style.height = `${H}px`;
    const g = cv.getContext('2d'); const grd = g.createLinearGradient(0, 0, W, H); grd.addColorStop(0, '#3a5068'); grd.addColorStop(1, '#6a5038'); g.fillStyle = grd; g.fillRect(0, 0, W, H);
    const words = ['Jo,', 'mir', 'gönd', 'hüt', 'zäme', 'uf', 'Basel']; const px = Math.max(10, H * style.size);
    g.font = `bold ${px}px ${style.font}`; const text = words.join(' '); const tw = g.measureText(text).width;
    const y = style.position === 'top' ? H * 0.15 : style.position === 'center' ? H / 2 : H * 0.85;
    g.fillStyle = style.background.length >= 7 ? style.background.slice(0, 7) : '#000'; g.globalAlpha = 0.6; g.fillRect((W - tw) / 2 - 10, y - px, tw + 20, px * 1.35); g.globalAlpha = 1;
    let x = (W - tw) / 2; words.forEach((w, i) => { g.fillStyle = style.mode !== 'classic' && i === 2 ? style.highlight : style.color; g.fillText(w, x, y); x += g.measureText(w + ' ').width; });
  }
  const save = h('button', { onclick: async () => { S.settings = await api('POST', '/api/settings', { subtitle_style: style }); toast('Untertitelstil gespeichert'); } }, 'Stil als Standard speichern');
  const st = { files: [] }; const out = h('div');
  const tbtn = h('button', { class: 'primary', onclick: async () => {
    if (!st.files.length) return toast('Datei wählen'); tbtn.disabled = true; out.innerHTML = ''; const pb = progressBox(); out.append(pb);
    try { const j = await pollJob(await api('POST', '/api/transcribe', { path: st.files[0], dialect: 'ch' }), pb.update); out.innerHTML = '';
      const tr = j.result.transcript;
      const fmt = h('select', {}, h('option', { value: '.srt' }, 'SRT'), h('option', { value: '.vtt' }, 'WebVTT'));
      out.append(h('div', { class: 'card' }, h('h2', {}, 'Transkript (Originalwortlaut, unsichere Wörter markiert)'),
        h('div', { class: 'transcript' }, ...tr.segments.map((s) => h('div', { class: 'seg' }, s.speaker ? h('span', { class: `spk ${s.speaker}` }, s.speaker) : null,
          h('span', { class: 'muted' }, fmtTime(s.start) + ' '), ...s.words.map((w) => h('span', { class: 'w' + (w.uncertain ? ' unc' : ''), title: `${Math.round(w.probability * 100)}%` }, w.text + ' '))))),
        h('div', { class: 'row', style: { marginTop: '10px' } }, fmt, h('button', { onclick: async () => {
          const x = await api('POST', '/api/subtitles/export', { transcript: tr, style, out: null });
          if (fmt.value === '.vtt') { const y = await api('POST', '/api/subtitles/export', { transcript: tr, style, out: x.path.replace(/\.srt$/, '.vtt') }); window.ae.showItem(y.path); }
          else window.ae.showItem(x.path); toast(`${x.cues} Untertitel exportiert`); } }, 'Exportieren'),
          h('button', { onclick: () => { S.pending = { path: st.files[0], data: j.result }; go('interview'); } }, 'Im Interview Editor schneiden'))));
    } catch (e) { out.innerHTML = ''; out.append(errorBox(e)); } tbtn.disabled = false; } }, 'Transkribieren');
  view().append(h('div', { class: 'grid g2' }, h('div', { class: 'card' }, h('h2', {}, 'Untertitelstil'),
    h('label', {}, 'Darstellung'), mode, h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Schrift'), font), h('div', {}, h('label', {}, 'Grösse (Anteil Bildhöhe)'), size)),
    h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Farbe'), color), h('div', {}, h('label', {}, 'Hervorhebung'), hl), h('div', {}, h('label', {}, 'Hintergrund (#RRGGBBAA)'), bg)),
    h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Position'), pos), h('div', {}, h('label', {}, 'Animation'), anim)), h('div', { style: { height: '10px' } }), save),
  h('div', { class: 'card' }, h('h2', {}, 'Vorschau'), cv)), h('div', { style: { height: '14px' } }),
  h('div', { class: 'card' }, h('h2', {}, 'Datei transkribieren'), mediaPicker(st, { single: true }), h('div', { style: { height: '8px' } }), tbtn), h('div', { style: { height: '14px' } }), out);
  requestAnimationFrame(preview);
}

// ------------------------------------------------------------------ export
async function Export() {
  setTitle('Export & Render', 'Native Resolve-Renderwarteschlange mit Profilen für YouTube und Social Media');
  const presets = await api('GET', '/api/presets').catch(() => ({}));
  const tlName = h('input', { value: S.exportTimeline || S.lastTimeline || '', placeholder: 'Name der Timeline' });
  const preset = h('select', {}, ...Object.entries(presets).map(([k, p]) => h('option', { value: k }, p.label)), h('option', { value: 'custom' }, 'Individuell…'));
  const cw = h('input', { type: 'number', value: 1920 }); const ch = h('input', { type: 'number', value: 1080 });
  const cfps = h('input', { type: 'number', step: 0.001, placeholder: 'Timeline' }); const cbr = h('input', { type: 'number', value: 16000 });
  const ccodec = h('select', {}, ...['H264', 'H265', 'ProRes'].map((c) => h('option', { value: c }, c)));
  const cfmt = h('select', {}, ...['mp4', 'mov'].map((c) => h('option', { value: c }, c)));
  const custom = h('div', { class: 'hidden' }, h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Breite'), cw), h('div', {}, h('label', {}, 'Höhe'), ch), h('div', {}, h('label', {}, 'Bildrate'), cfps)),
    h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Codec'), ccodec), h('div', {}, h('label', {}, 'Container'), cfmt), h('div', {}, h('label', {}, 'Bitrate (kbit/s)'), cbr)));
  preset.onchange = () => custom.classList.toggle('hidden', preset.value !== 'custom');
  const dir = h('input', { placeholder: 'Standard: Videos\\AutoEdit AI' });
  const status = h('div');
  const startBtn = h('button', { class: 'primary', onclick: async () => {
    const body = { timeline: tlName.value, preset: preset.value, target_dir: dir.value || null };
    if (preset.value === 'custom') Object.assign(body, { width: cw.value, height: ch.value, codec: ccodec.value, format: cfmt.value, bitrate_kbps: cbr.value, fps: cfps.value ? Number(cfps.value) : null });
    try { const r = await api('POST', '/api/export', body); status.innerHTML = ''; const pb = progressBox(); status.append(pb);
      for (;;) { const s = await api('GET', `/api/export/status?job=${encodeURIComponent(r.job)}`);
        pb.update({ progress: (s.progress || 0) / 100, stage: 'render', message: s.status, elapsed: '' });
        if (['Complete', 'Failed', 'Cancelled'].includes(s.status)) { status.append(h('div', { class: s.status === 'Complete' ? 'msg ok' : 'msg err' }, `Render ${s.status}: ${r.target}`)); break; }
        await new Promise((x) => setTimeout(x, 1500)); }
    } catch (e) { status.innerHTML = ''; status.append(errorBox(e)); } } }, '▶ Rendern');
  view().append(h('div', { class: 'card' }, h('h2', {}, 'Render-Auftrag'), h('label', {}, 'Timeline'), tlName, h('label', {}, 'Exportprofil'), preset, custom,
    h('label', {}, 'Zielordner'), h('div', { class: 'row' }, dir, h('button', { class: 'auto', onclick: async () => { const d = await window.ae.pickFolder(); if (d) dir.value = d; } }, '…')),
    h('div', { style: { height: '10px' } }), startBtn, status));
}

// ------------------------------------------------------------------ settings
async function Settings() {
  setTitle('Einstellungen', 'Musikordner, KI-Modelle, Pegel, Profile und Diagnose');
  const s = S.settings = await api('GET', '/api/settings');
  const folders = h('textarea', {}, (s.music_folders || []).join('\n'));
  const epi = h('input', { value: s.epidemic_folder || '' });
  const model = h('input', { value: s.whisper_model, list: 'models' });
  const dl = h('datalist', { id: 'models' }, ...['large-v3', 'large-v3-turbo', 'medium', 'small'].map((m) => h('option', { value: m })));
  const device = h('select', {}, ...['auto', 'cuda', 'cpu'].map((d) => h('option', { value: d, selected: s.device === d }, d)));
  const diar = h('select', {}, ...['auto', 'local', 'pyannote', 'off'].map((d) => h('option', { value: d, selected: s.diarization === d }, d)));
  const hf = h('input', { type: 'password', value: s.hf_token || '', placeholder: 'nur für pyannote (optional, eigener Token)' });
  const builder = h('select', {}, ...[['auto', 'Automatisch (FCPXML bei Speed-Ramps/Übergängen)'], ['api', 'Nur Scripting-API'], ['fcpxml', 'Immer FCPXML-Import']].map(([v, l]) => h('option', { value: v, selected: s.timeline_builder === v }, l)));
  const afps = h('input', { type: 'number', step: 0.5, value: s.analysis_fps });
  const still = h('input', { type: 'number', step: 0.5, min: 0.5, max: 60, value: s.still_duration || 5 });
  const lv = {}; const levels = h('div', {}, ...[['original', 'Originalton'], ['speech', 'Sprache'], ['music', 'Hintergrundmusik'], ['sfx', 'Soundeffekte']].map(([k, l]) => {
    const val = h('span', { class: 'auto' }, `${s.levels_db[k]} dB`); lv[k] = h('input', { type: 'range', min: -40, max: 6, step: 1, value: s.levels_db[k], oninput: (e) => { val.textContent = `${e.target.value} dB`; } });
    return h('div', { class: 'row' }, h('span', { class: 'auto', style: { width: '130px' } }, l), lv[k], val); }));
  const duck = h('input', { type: 'number', value: s.duck_db });
  const llm = h('select', {}, h('option', { value: 'none', selected: s.llm.provider === 'none' }, 'Aus (lokale Regeln)'), h('option', { value: 'anthropic', selected: s.llm.provider === 'anthropic' }, 'Claude (eigener API-Key in Umgebungsvariable)'));
  const backup = h('input', { type: 'checkbox', checked: s.backup_before_edit });
  const save = h('button', { class: 'primary', onclick: async () => {
    S.settings = await api('POST', '/api/settings', { music_folders: folders.value.split('\n').map((x) => x.trim()).filter(Boolean), epidemic_folder: epi.value.trim(),
      whisper_model: model.value.trim(), device: device.value, diarization: diar.value, hf_token: hf.value, timeline_builder: builder.value,
      analysis_fps: Number(afps.value), still_duration: Number(still.value), duck_db: Number(duck.value), backup_before_edit: backup.checked, llm: Object.assign({}, s.llm, { provider: llm.value }),
      levels_db: Object.fromEntries(Object.entries(lv).map(([k, el]) => [k, Number(el.value)])) });
    toast('Einstellungen gespeichert'); } }, 'Speichern');
  const diag = h('div', { class: 'log' }, 'Lade…');
  api('GET', '/api/status').then((st) => { diag.textContent = JSON.stringify(st, null, 1); }).catch((e) => { diag.textContent = JSON.stringify(e, null, 1); });
  const profBox = h('div');
  const renderProfiles = () => { profBox.innerHTML = ''; profBox.append(h('div', { class: 'list' }, ...S.profiles.map((p) => h('div', { class: 'it' }, h('span', { class: 'grow' }, p.label), h('span', { class: 'tag' }, p.mode),
    p.builtin ? h('span', { class: 'tag' }, 'Standard') : h('button', { class: 'small', onclick: async () => { await api('DELETE', `/api/profiles/${p.id}`); S.profiles = await api('GET', '/api/profiles'); renderProfiles(); } }, 'Löschen'))))); };
  renderProfiles();
  const pBase = h('select', {}, ...S.profiles.map((p) => h('option', { value: p.id }, p.label)));
  const pName = h('input', { placeholder: 'Name des eigenen Profils' }); const pJson = h('textarea', { style: { minHeight: '140px', fontFamily: 'Consolas, monospace' } });
  pBase.onchange = async () => { const r = await api('GET', `/api/profiles/${pBase.value}`); delete r.id; pJson.value = JSON.stringify(r, null, 1); }; pBase.onchange();
  const pSave = h('button', { onclick: async () => {
    try { const rules = JSON.parse(pJson.value); rules.label = pName.value || rules.label; rules.based_on = pBase.value;
      await api('POST', '/api/profiles', { id: (pName.value || 'profil').replace(/\s+/g, '_').toLowerCase(), rules }); S.profiles = await api('GET', '/api/profiles'); renderProfiles(); toast('Profil gespeichert');
    } catch (e) { toast('Ungültiges Profil: ' + (e.message || e)); } } }, 'Als eigenes Profil speichern');
  view().append(h('div', { class: 'grid g2' },
    h('div', { class: 'card' }, h('h2', {}, 'Musik'), h('label', {}, 'Musikordner (einer pro Zeile)'), folders, h('label', {}, 'Epidemic-Sound-Downloadordner'), h('div', { class: 'row' }, epi,
      h('button', { class: 'auto', onclick: async () => { const d = await window.ae.pickFolder(); if (d) epi.value = d; } }, '…')),
      h('h3', {}, 'Pegel'), levels, h('label', {}, 'Musikabsenkung bei Sprache (dB)'), duck),
    h('div', { class: 'card' }, h('h2', {}, 'KI & Verarbeitung'), h('label', {}, 'Whisper-Modell (Name oder Ordner eines CTranslate2-Modells)'), model, dl,
      h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Rechengerät'), device), h('div', {}, h('label', {}, 'Analyse-Bilder pro Sekunde'), afps)),
      h('label', {}, 'Standardlänge für Fotos (Sekunden, max. so lang wie die Standbilddauer in Resolve)'), still,
      h('div', { class: 'row' }, h('div', {}, h('label', {}, 'Sprechererkennung'), diar), h('div', {}, h('label', {}, 'Timeline-Erstellung'), builder)), h('label', {}, 'Hugging-Face-Token'), hf,
      h('label', {}, 'Freitext-KI (optional)'), llm, h('label', { class: 'check' }, backup, 'Vor jeder Timeline-Erstellung Projekt-Backup (.drp)'),
      h('div', { style: { height: '10px' } }), save)),
  h('div', { style: { height: '14px' } }),
  h('div', { class: 'grid g2' }, h('div', { class: 'card' }, h('h2', {}, 'Profile'), profBox, h('h3', {}, 'Neues Profil'), h('label', {}, 'Basis'), pBase, h('label', {}, 'Name'), pName,
    h('label', {}, 'Regeln (JSON)'), pJson, h('div', { style: { height: '8px' } }), pSave),
  h('div', { class: 'card' }, h('h2', {}, 'Diagnose'), diag, h('div', { style: { height: '8px' } }), h('div', { class: 'row' },
    h('button', { onclick: async () => { const r = await api('POST', '/api/cache/clear'); toast(`${r.removed} Cache-Einträge gelöscht`); } }, 'Analyse-Cache leeren'),
    h('button', { onclick: async () => { const b = await window.ae.backendState(); diag.textContent = b.log || 'kein Log'; } }, 'Backend-Log'),
    h('button', { onclick: async () => { await window.ae.restartBackend(); toast('Backend neu gestartet'); } }, 'Backend neu starten')))));
}

// ------------------------------------------------------------------ boot
async function boot() {
  buildNav();
  document.getElementById('btnUndo').onclick = async () => {
    if (!confirm('Die zuletzt von AutoEdit AI erstellte Timeline und ihren Bin entfernen? (Ein Projekt-Backup bleibt erhalten.)')) return;
    try { const r = await api('POST', '/api/undo', {}); toast(r.message); } catch (e) { toast(e.message || 'Rückgängig fehlgeschlagen'); }
  };
  const conn = document.getElementById('conn'); const txt = document.getElementById('connText');
  for (let i = 0; i < 60; i++) {
    try { await api('GET', '/api/ping'); break; } catch (e) { txt.textContent = 'Starte KI-Backend…'; await new Promise((r) => setTimeout(r, 1000)); }
  }
  try {
    S.settings = await api('GET', '/api/settings'); S.profiles = await api('GET', '/api/profiles');
    const st = await api('GET', '/api/status');
    document.getElementById('ver').textContent = `v${st.version} · ${st.hardware.cuda ? 'GPU: ' + st.hardware.gpu_name : 'CPU-Modus'}`;
    if (st.resolve) { conn.className = 'conn ok'; txt.textContent = `${st.resolve.product} ${st.resolve.version}`; }
    else { conn.className = 'conn err'; txt.textContent = 'Resolve nicht verbunden'; conn.title = (st.resolve_error || {}).hint || ''; }
  } catch (e) { conn.className = 'conn err'; txt.textContent = 'Backend-Fehler'; view().append(errorBox(e)); return; }
  window.ae.on('backend-exit', () => { conn.className = 'conn err'; txt.textContent = 'Backend beendet'; });
  go('dashboard');
}
boot();
