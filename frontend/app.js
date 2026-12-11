// Page behaviour: asks the Snappy server (app.py) for a report and fills it in.
// Everything from Google is put on the page with textContent, never as HTML.

// View only: the server (app.py, report.py) checks links, rates, formats, words and sorts everything.
const TIMEOUT_MS = 140000; // a bit over the server's longest wait: 135 s on a region worker
const OFFLINE = 'We could not connect. Check your internet connection and try again.';
const FAILED = 'Something went wrong while testing. Please try again.';
const WAIT_MESSAGES = [
  'Opening your page… This takes about half a minute.',
  'Watching it load…',
  'Timing when things appear on screen…',
  'Checking for freezes and jumps…',
  'Looking for the biggest wins…',
  'Almost done, writing your report…',
];

const $ = (id) => document.getElementById(id);

// Tailwind class strings, spelled out in full so the Tailwind build finds them.
const FILL = { good: 'bg-good', ok: 'bg-ok', poor: 'bg-poor' };
const STROKE = { good: 'stroke-good', ok: 'stroke-ok', poor: 'stroke-poor' };
const FILE_COLOR = { document: 'bg-accent', script: 'bg-ok', stylesheet: 'bg-css', image: 'bg-good', font: 'bg-font' };
const NUM = 'inline-grid h-7 min-w-10 place-items-center rounded-sm font-medium text-bg tabular-nums';
const SWITCH = 'min-h-13 cursor-pointer bg-surface-2 px-7 font-medium text-ink transition duration-140 ease-out-expo active:scale-97 enabled:hover:bg-quiet-hover disabled:cursor-progress disabled:opacity-55';
const num = (rating, text) => el('span', `${NUM} ${FILL[rating] || 'bg-muted'}`, text);
let lastTest = null;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

// Returns the plain-English summary; the server validates the link, calls Google and caches.
async function fetchTest(url, device, region) {
  let res;
  try {
    res = await fetch(`/api/report?${new URLSearchParams({ url, device, region })}`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch (err) {
    throw new Error(err.name === 'TimeoutError'
      ? 'The test took too long. Very slow sites sometimes do this. Please try again.'
      : OFFLINE);
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || FAILED);
  return body;
}

/* ---------- single test ---------- */

function startWaiting() {
  const status = $('status');
  const bar = $('progress');
  let i = 0;
  status.textContent = WAIT_MESSAGES[0];
  bar.hidden = false;
  delete bar.dataset.run;
  void bar.offsetWidth; // restart the bar animation
  bar.dataset.run = '';
  const timer = setInterval(() => {
    i = Math.min(i + 1, WAIT_MESSAGES.length - 1);
    status.textContent = WAIT_MESSAGES[i];
  }, 6000);
  return () => { clearInterval(timer); bar.hidden = true; };
}

async function runTest(url, device, region = '') {
  const button = $('test-button');
  const status = $('status');
  button.disabled = true;
  $('switch-devices').disabled = true;
  delete status.dataset.error;
  const stop = startWaiting();
  try {
    const s = await fetchTest(url, device, region);
    stop();
    status.textContent = '';
    $('url').value = s.url;
    lastTest = { url, region };
    showReport(s);
  } catch (err) {
    stop();
    status.textContent = err.message;
    status.dataset.error = '';
  } finally {
    button.disabled = false;
    $('switch-devices').disabled = false;
  }
}

$('test-form').addEventListener('submit', (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  runTest($('url').value.trim(), form.get('device'), form.get('region'));
});

$('test-another').addEventListener('click', () => {
  $('url').value = '';
  $('test').scrollIntoView({ behavior: 'smooth' });
  $('url').focus({ preventScroll: true });
});

function switchButton(d) {
  const b = el('button', SWITCH, d.label);
  b.type = 'button';
  b.addEventListener('click', () => {
    // Tablet and small phone have no radio on the form; they are offered only here.
    const radio = document.querySelector(`input[name="device"][value="${d.device}"]`);
    if (radio) radio.checked = true;
    $('test').scrollIntoView({ behavior: 'smooth' });
    runTest(lastTest.url, d.device, lastTest.region);
  });
  return b;
}

/* ---------- report ---------- */

function showReport(s) {
  const report = $('report');
  report.hidden = false;

  // Score ring
  const C = 2 * Math.PI * 52;
  const fill = $('ring-fill');
  fill.style.strokeDasharray = `${C}`;
  fill.style.strokeDashoffset = `${C}`;
  fill.classList.remove(...Object.values(STROKE));
  fill.classList.toggle('stroke-muted', !STROKE[s.rating]);
  if (STROKE[s.rating]) fill.classList.add(STROKE[s.rating]);
  $('score-num').textContent = s.scoreLabel;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    fill.style.strokeDashoffset = `${C * (1 - (s.score || 0) / 100)}`;
  }));

  $('verdict').textContent = s.verdict;
  // Local time is the visitor's own, so only the browser can format it.
  const when = s.fetchTime ? new Date(s.fetchTime).toLocaleString() : '';
  $('report-meta').textContent = when ? `${s.meta} · ${when}` : s.meta;
  const sw = $('switch-devices');
  sw.replaceChildren(sw.querySelector('legend'), ...s.otherDevices.map(switchButton));

  const subs = $('subscores');
  subs.replaceChildren(...s.subscores.map((x) => {
    const li = el('li', 'flex items-center gap-3');
    li.append(num(x.rating, x.score), el('span', null, x.name));
    return li;
  }));

  const shot = $('final-shot');
  shot.closest('figure').hidden = !s.finalShot;
  if (s.finalShot) shot.src = s.finalShot;

  $('filmstrip').replaceChildren(...s.filmstrip.map((f) => {
    const li = el('li', 'w-[110px] flex-none snap-start text-sm text-muted');
    const img = el('img', 'mb-1.5 h-auto w-[110px] rounded-sm bg-surface');
    img.src = f.src;
    img.alt = `Screen at ${f.label}`;
    li.append(img, el('span', null, f.label));
    return li;
  }));

  $('metrics').replaceChildren(...s.metrics.map(metricRow));

  $('field-note').textContent = s.field.note;
  $('field').replaceChildren(...s.field.metrics.map(metricRow));

  $('tips').replaceChildren(...(s.tipsNote ? [el('li', 'rounded-md bg-surface px-7 py-6', s.tipsNote)] : s.tips.map(tipItem)));

  $('culprits').replaceChildren(...(s.culpritsNote ? [el('p', 'note', s.culpritsNote)] : s.culprits.map(culpritGroup)));

  $('weight-note').textContent = s.weightNote;
  $('weight').replaceChildren(...s.weight.map((w) => {
    const li = el('li', 'grid grid-cols-[110px_1fr] items-center gap-x-4 gap-y-1');
    const bar = el('span', 'relative h-4.5 bg-surface-2');
    const size = el('span', 'absolute inset-y-0 left-0 bg-accent');
    size.style.width = `${w.percent}%`;
    bar.append(size);
    li.append(el('span', 'font-medium', w.label), bar, el('span', 'col-start-2 text-[15px] text-muted', w.detail));
    return li;
  }));

  renderWaterfall(s);

  $('third-block').hidden = !s.thirdParties.length;
  $('third').replaceChildren(...s.thirdParties.map((t) => {
    const tr = el('tr');
    tr.append(el('td', null, t.name), el('td', null, t.size), el('td', null, t.blockingTime));
    return tr;
  }));

  report.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function metricRow(m) {
  const li = el('li', 'grid grid-cols-[14px_1fr_auto] items-center gap-x-4 rounded-md bg-surface px-5.5 py-4.5');
  li.append(el('span', `size-3.5 rounded-full ${FILL[m.rating] || 'bg-muted'}`), el('span', 'font-medium', m.name), el('span', 'text-2xl font-light tracking-[-0.02em] tabular-nums', m.value));
  if (m.ratingWords) li.append(el('span', 'sr-only', ` (${m.ratingWords})`));
  if (m.explain) li.append(el('span', 'col-start-2 col-end-[-1] mt-1 text-[15px] text-muted', m.explain));
  return li;
}

function tipItem(t) {
  const li = el('li', 'rounded-md bg-field px-7 py-6 text-field-ink');
  li.append(el('p', 'max-w-[44ch] text-lead leading-[1.3]', t.plain));
  if (t.impact) li.append(el('p', 'mt-2 font-medium text-error-dark', t.impact));
  const more = el('details', 'mt-3 text-[15px]');
  more.append(el('summary', 'cursor-pointer text-field-muted', 'Details for whoever builds your site'), el('p', 'mt-2 max-w-[70ch] text-field-body', t.technical));
  li.append(more);
  return li;
}

function culpritGroup({ title, help, nodes }) {
  const div = el('div');
  div.append(el('h4', 'text-body font-medium', title), el('p', 'note mb-3.5', help));
  nodes.forEach((n) => {
    const box = el('div', 'mt-1.5 rounded-md bg-surface px-5 py-4');
    box.setAttribute('data-ui', '');
    if (n.label) box.append(el('p', 'mb-1.5 font-medium', n.label));
    if (n.snippet) {
      const pre = el('pre', 'm-0 text-sm whitespace-pre-wrap wrap-anywhere text-muted');
      pre.append(el('code', null, n.snippet));
      box.append(pre);
    }
    div.append(box);
  });
  return div;
}

function renderWaterfall({ requests, timelineEnd, timelineNote }) {
  const wrap = $('waterfall');
  wrap.replaceChildren();
  if (timelineNote) {
    wrap.append(el('p', 'note', timelineNote));
    return;
  }
  requests.forEach((r) => {
    const row = el('div', 'grid min-w-160 grid-cols-[minmax(160px,2.2fr)_80px_4fr_64px] items-center gap-3 py-1');
    const label = el('span', 'truncate', r.name);
    label.title = r.url;
    const track = el('span', 'relative h-3');
    const bar = el('span', `absolute inset-y-0 rounded-xs ${FILE_COLOR[r.kind] || 'bg-muted'}`);
    bar.style.left = `${r.left}%`;
    bar.style.width = `${r.width}%`;
    track.append(bar);
    row.append(label, el('span', 'text-muted', r.type), track, el('span', 'text-right text-muted tabular-nums', r.duration));
    wrap.append(row);
  });
  wrap.append(el('p', 'mt-2.5 text-right text-muted', timelineEnd));
}

/* ---------- batch ---------- */

// The server dedupes, caps, runs and sorts the batch; each streamed line is the whole table.
function showBatch(b, device, region) {
  $('batch-status').textContent = b.status;
  $('batch-body').replaceChildren(...b.rows.map((r) => {
    const tr = el('tr');
    tr.append(el('td', 'max-w-80 wrap-anywhere', r.input));
    if (r.pending) {
      tr.append(el('td', null, '…'), el('td'), el('td'), el('td'), el('td'));
    } else if (r.error) {
      const msg = el('td', null, r.error);
      msg.colSpan = 4;
      tr.append(el('td', null, 'Could not test'), msg);
    } else {
      const score = el('td');
      score.append(num(r.rating, r.scoreLabel));
      const open = el('button', 'cursor-pointer py-1 font-medium text-error-dark underline underline-offset-[0.2em]', 'Full report');
      open.type = 'button';
      open.addEventListener('click', () => runTest(r.input, device, region)); // cached on the server, so instant
      const cell = el('td');
      cell.append(open);
      tr.append(score, el('td', null, r.lcp), el('td', null, r.tbt), el('td', null, r.cls), cell);
    }
    return tr;
  }));
}

$('batch-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const status = $('batch-status');
  const button = $('batch-button');
  const form = new FormData(e.target);
  const device = form.get('batch-device');
  const region = form.get('batch-region');
  delete status.dataset.error;
  button.disabled = true;
  try {
    const res = await fetch('/api/batch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ urls: $('batch-urls').value, device, region }),
    }).catch(() => { throw new Error(OFFLINE); });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || FAILED);
    $('batch-results').hidden = false;
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = '';
    let last = null;
    for (;;) {
      const { value, done } = await reader.read().catch(() => { throw new Error(OFFLINE); });
      if (done) break;
      const lines = (buf + value).split('\n');
      buf = lines.pop();
      lines.forEach((line) => { last = JSON.parse(line); showBatch(last, device, region); });
    }
    // The server always finishes every row; rows still waiting mean the connection was cut.
    if (!last || last.rows.some((r) => r.pending)) throw new Error(OFFLINE);
  } catch (err) {
    status.textContent = err.message;
    status.dataset.error = '';
  } finally {
    button.disabled = false;
  }
});

/* ---------- test locations ---------- */

// The server lists the places it can test from (REGIONS); with none, the pickers stay hidden.
fetch('/api/regions').then((res) => res.json()).then((names) => {
  if (!Array.isArray(names) || !names.length) return;
  ['region', 'batch-region'].forEach((id) => {
    $(id).append(...names.map((name) => {
      const option = el('option', null, name);
      option.value = name;
      return option;
    }));
    $(`${id}-pick`).hidden = false;
  });
}).catch(() => {});

/* ---------- entrances ---------- */

// Hidden only once this script runs, so the content shows without JavaScript.
if ('IntersectionObserver' in window) {
  const io = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        delete entry.target.dataset.hide;
        io.unobserve(entry.target);
      }
    });
  }, { threshold: 0.15 });
  document.querySelectorAll('[data-reveal]').forEach((n) => { n.dataset.hide = ''; io.observe(n); });
}
