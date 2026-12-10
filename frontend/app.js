// Page behaviour: asks the Snappy server (app.py) for a report and fills it in.
// Everything from Google is put on the page with textContent, never as HTML.

const TIMEOUT_MS = 130000; // a bit over the server's 120 s wait on Google
const BATCH_LIMIT = 50;
const BATCH_PARALLEL = 3;
const WAIT_MESSAGES = [
  'Opening your page on a test device… This takes about half a minute.',
  'Watching it load, file by file…',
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
const NOTE = 'mt-2 max-w-[46ch] text-body text-muted';
const NUM = 'inline-grid h-7 min-w-10 place-items-center rounded-sm font-medium text-bg tabular-nums';
const num = (rating, text) => el('span', `${NUM} ${FILL[rating] || 'bg-muted'}`, text);
let lastTest = null;

function rateScore(score) {
  if (score == null) return 'none';
  if (score >= 0.9) return 'good';
  if (score >= 0.5) return 'ok';
  return 'poor';
}

function formatMs(ms) {
  if (ms == null || Number.isNaN(ms)) return 'n/a';
  // Compare after rounding, so 999.6 reads "1.0 s" and not "1000 ms".
  return Math.round(ms) >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

function formatBytes(bytes) {
  if (!bytes) return '0 KB';
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function verdict(rating) {
  return {
    good: 'Fast. Most visitors will not wait at all.',
    ok: 'Okay, but visitors notice the wait.',
    poor: 'Slow. Many visitors leave before it loads.',
  }[rating] || 'We could not score this page.';
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

// Returns the plain-English summary; the server validates the link, calls Google and caches.
async function fetchTest(url, device) {
  let res;
  try {
    res = await fetch(`/api/report?${new URLSearchParams({ url, device })}`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch (err) {
    throw new Error(err.name === 'TimeoutError'
      ? 'The test took too long. Very slow sites sometimes do this. Please try again.'
      : 'We could not connect. Check your internet connection and try again.');
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || 'Something went wrong while testing. Please try again.');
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

async function runTest(url, device) {
  const button = $('test-button');
  const status = $('status');
  button.disabled = true;
  $('switch-device').disabled = true;
  delete status.dataset.error;
  const stop = startWaiting();
  try {
    const s = await fetchTest(url, device);
    stop();
    status.textContent = '';
    $('url').value = s.url;
    lastTest = { url, device };
    showReport(s);
  } catch (err) {
    stop();
    status.textContent = err.message;
    status.dataset.error = '';
  } finally {
    button.disabled = false;
    $('switch-device').disabled = false;
  }
}

$('test-form').addEventListener('submit', (e) => {
  e.preventDefault();
  runTest($('url').value.trim(), new FormData(e.target).get('device'));
});

$('test-another').addEventListener('click', () => {
  $('url').value = '';
  $('test').scrollIntoView({ behavior: 'smooth' });
  $('url').focus({ preventScroll: true });
});

$('switch-device').addEventListener('click', () => {
  if (!lastTest) return;
  const other = lastTest.device === 'mobile' ? 'desktop' : 'mobile';
  document.querySelector(`input[name="device"][value="${other}"]`).checked = true;
  $('test').scrollIntoView({ behavior: 'smooth' });
  runTest(lastTest.url, other);
});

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
  $('score-num').textContent = s.score == null ? '?' : s.score;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    fill.style.strokeDashoffset = `${C * (1 - (s.score || 0) / 100)}`;
  }));

  $('verdict').textContent = verdict(s.rating);
  const when = s.fetchTime ? new Date(s.fetchTime).toLocaleString() : '';
  $('report-meta').textContent = `${s.url} · tested on ${s.device === 'mobile' ? 'a phone' : 'a computer'}${when ? ` · ${when}` : ''}`;
  $('switch-device').textContent = s.device === 'mobile' ? 'Now test it on a computer' : 'Now test it on a phone';

  const subs = $('subscores');
  subs.replaceChildren(...s.subscores.map((x) => {
    const li = el('li', 'flex items-center gap-3');
    li.append(num(rateScore(x.score / 100), x.score), el('span', null, x.name));
    return li;
  }));

  const shot = $('final-shot');
  shot.closest('figure').hidden = !s.finalShot;
  if (s.finalShot) shot.src = s.finalShot;

  $('filmstrip').replaceChildren(...s.filmstrip.map((f) => {
    const li = el('li', 'w-[110px] flex-none snap-start text-sm text-muted');
    const img = el('img', 'mb-1.5 h-auto w-[110px] rounded-sm bg-surface');
    img.src = f.src;
    img.alt = `Screen at ${formatMs(f.time)}`;
    li.append(img, el('span', null, formatMs(f.time)));
    return li;
  }));

  $('metrics').replaceChildren(...s.metrics.map(metricRow));

  if (s.field) {
    $('field-note').textContent = s.field.wholeSite
      ? 'This page alone has too few visitors, so this is your whole website, from Chrome users over the last 28 days.'
      : 'From Chrome users who visited this page over the last 28 days. This is what people really experienced.';
    $('field').replaceChildren(...s.field.metrics.map(metricRow));
  } else {
    $('field-note').textContent = 'Google does not have enough visitor data for this site yet. That is normal for smaller sites; the test numbers above still apply.';
    $('field').replaceChildren();
  }

  $('tips').replaceChildren(...(s.tips.length ? s.tips.map(tipItem) : [el('li', 'rounded-md bg-surface px-7 py-6', 'Nothing major to fix. Nice work.')]));

  const culprits = $('culprits');
  culprits.replaceChildren();
  if (s.lcpNodes.length) culprits.append(culpritGroup('Your main content is this', 'It is what visitors wait for. Make it load first and keep it small.', s.lcpNodes));
  if (s.shiftNodes.length) culprits.append(culpritGroup('These pieces move while loading', 'Give them a fixed size so the rest of the page stays still.', s.shiftNodes));
  if (!culprits.children.length) culprits.append(el('p', NOTE, 'No single piece stands out. Good.'));

  $('weight-note').textContent = `${formatBytes(s.totalBytes)} in ${s.totalRequests} files. Under 2 MB is good for phones.`;
  const maxBytes = Math.max(1, ...s.weight.map((w) => w.bytes));
  $('weight').replaceChildren(...s.weight.map((w) => {
    const li = el('li', 'grid grid-cols-[110px_1fr] items-center gap-x-4 gap-y-1');
    const bar = el('span', 'relative h-4.5 bg-surface-2');
    const size = el('span', 'absolute inset-y-0 left-0 bg-accent');
    size.style.width = `${(w.bytes / maxBytes) * 100}%`;
    bar.append(size);
    li.append(el('span', 'font-medium', w.label), bar, el('span', 'col-start-2 text-[15px] text-muted', `${formatBytes(w.bytes)} · ${w.count} ${w.count === 1 ? 'file' : 'files'}`));
    return li;
  }));

  renderWaterfall(s.requests);

  $('third-block').hidden = !s.thirdParties.length;
  $('third').replaceChildren(...s.thirdParties.map((t) => {
    const tr = el('tr');
    tr.append(el('td', null, t.name), el('td', null, formatBytes(t.bytes)), el('td', null, formatMs(t.blocking)));
    return tr;
  }));

  report.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function metricRow(m) {
  const li = el('li', 'grid grid-cols-[14px_1fr_auto] items-center gap-x-4 rounded-md bg-surface px-5.5 py-4.5');
  li.append(el('span', `size-3.5 rounded-full ${FILL[m.rating] || 'bg-muted'}`), el('span', 'font-medium', m.name), el('span', 'text-2xl font-light tracking-[-0.02em] tabular-nums', m.value));
  const label = { good: 'good', ok: 'needs work', poor: 'slow' }[m.rating];
  if (label) li.append(el('span', 'sr-only', ` (${label})`));
  if (m.explain) li.append(el('span', 'col-start-2 col-end-[-1] mt-1 text-[15px] text-muted', m.explain));
  return li;
}

function tipItem(t) {
  const li = el('li', 'rounded-md bg-field px-7 py-6 text-field-ink');
  li.append(el('p', 'max-w-[44ch] text-lead leading-[1.3]', t.plain));
  if (t.savings >= 100) li.append(el('p', 'mt-2 font-medium text-error-dark', `Could save about ${formatMs(t.savings)}`));
  else if (t.display) li.append(el('p', 'mt-2 font-medium text-error-dark', t.display));
  const more = el('details', 'mt-3 text-[15px]');
  more.append(el('summary', 'cursor-pointer text-field-muted', 'Technical details for your web developer'), el('p', 'mt-2 max-w-[70ch] text-field-body', `${t.title}. ${t.detail}`));
  li.append(more);
  return li;
}

function culpritGroup(title, help, nodes) {
  const div = el('div');
  div.append(el('h4', 'text-body font-medium', title), el('p', `${NOTE} mb-3.5`, help));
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

function renderWaterfall(requests) {
  const wrap = $('waterfall');
  wrap.replaceChildren();
  if (!requests.length) {
    wrap.append(el('p', NOTE, 'No timeline available for this test.'));
    return;
  }
  const end = Math.max(1, ...requests.map((r) => r.end)); // never divide by 0
  requests.forEach((r) => {
    const row = el('div', 'grid min-w-160 grid-cols-[minmax(160px,2.2fr)_80px_4fr_64px] items-center gap-3 py-1');
    let name = r.url;
    try { const u = new URL(r.url); name = u.hostname + u.pathname; } catch { /* data: and blob: links stay as they are */ }
    const label = el('span', 'truncate', name);
    label.title = r.url;
    const track = el('span', 'relative h-3');
    const bar = el('span', `absolute inset-y-0 rounded-xs ${FILE_COLOR[r.type.toLowerCase()] || 'bg-muted'}`);
    bar.style.left = `${(r.start / end) * 100}%`;
    bar.style.width = `${Math.max(0.5, ((r.end - r.start) / end) * 100)}%`;
    track.append(bar);
    row.append(label, el('span', 'text-muted', r.type), track, el('span', 'text-right text-muted tabular-nums', formatMs(r.end - r.start)));
    wrap.append(row);
  });
  wrap.append(el('p', 'mt-2.5 text-right text-muted', `0 s to ${formatMs(end)}`));
}

/* ---------- batch ---------- */

$('batch-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const status = $('batch-status');
  const lines = $('batch-urls').value.split(/\s+/).filter(Boolean);
  // The server checks each link; bad ones show up as failed rows.
  const urls = [...new Set(lines)].slice(0, BATCH_LIMIT);
  const skipped = lines.length - urls.length;
  delete status.dataset.error;
  if (!urls.length) {
    status.textContent = 'Paste at least one website link, like yourwebsite.com';
    status.dataset.error = '';
    return;
  }
  const device = new FormData(e.target).get('batch-device');
  const body = $('batch-body');
  const button = $('batch-button');
  button.disabled = true;
  $('batch-results').hidden = false;

  const rows = urls.map((url) => {
    const tr = el('tr');
    tr.append(el('td', 'max-w-80 wrap-anywhere', url), el('td', null, '…'), el('td', null, ''), el('td', null, ''), el('td', null, ''), el('td'));
    return { url, tr, score: null };
  });
  body.replaceChildren(...rows.map((r) => r.tr));

  let done = 0;
  const progress = () => {
    status.textContent = `${done} of ${urls.length} tested${skipped > 0 ? ` · ${skipped} lines skipped (repeats or over ${BATCH_LIMIT})` : ''}`;
  };
  progress();

  const queue = [...rows];
  const worker = async () => {
    while (queue.length) {
      const row = queue.shift();
      const cells = row.tr.children;
      try {
        const s = await fetchTest(row.url, device);
        const pick = (name) => (s.metrics.find((m) => m.name === name) || {}).value || 'n/a';
        row.score = s.score;
        cells[1].replaceChildren(num(s.rating, s.score == null ? '?' : s.score));
        cells[2].textContent = pick('Main content appears');
        cells[3].textContent = pick('Page freezes for');
        cells[4].textContent = pick('Things jump around');
        const open = el('button', 'cursor-pointer py-1 font-medium text-error-dark underline underline-offset-[0.2em]', 'Full report');
        open.type = 'button';
        open.addEventListener('click', () => { lastTest = { url: row.url, device }; showReport(s); });
        cells[5].replaceChildren(open);
      } catch (err) {
        row.score = -1;
        cells[1].textContent = 'Failed';
        cells[2].colSpan = 4;
        cells[2].textContent = err.message;
        [3, 4, 5].forEach((i) => cells[i].hidden = true);
      }
      done += 1;
      progress();
    }
  };
  await Promise.all(Array.from({ length: Math.min(BATCH_PARALLEL, rows.length) }, worker));

  // Slowest first; unscored then failed tests at the bottom.
  const rank = (r) => (r.score == null ? 101 : r.score < 0 ? 102 : r.score);
  rows.sort((a, b) => rank(a) - rank(b));
  body.replaceChildren(...rows.map((r) => r.tr));
  button.disabled = false;
});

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
