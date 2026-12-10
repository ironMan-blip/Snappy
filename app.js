// Page behaviour: runs tests through Google PageSpeed Insights and fills in the report.
// Everything from Google is put on the page with textContent, never as HTML.

const API = 'https://www.googleapis.com/pagespeedonline/v5/runPagespeed';
const TIMEOUT_MS = 120000;
const BATCH_LIMIT = 50;
const BATCH_PARALLEL = 3;
const WAIT_MESSAGES = [
  'Opening your page on a test device…',
  'Watching it load, file by file…',
  'Timing when things appear on screen…',
  'Checking for freezes and jumps…',
  'Looking for the biggest wins…',
  'Almost done, writing your report…',
];

const $ = (id) => document.getElementById(id);
const cache = new Map(); // "device|url" -> Google's answer, so switching back is instant
let lastTest = null;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

async function fetchTest(url, device) {
  const key = typeof GOOGLE_API_KEY !== 'undefined' ? GOOGLE_API_KEY.trim() : '';
  const cached = cache.get(`${device}|${url}`);
  if (cached) return cached;

  const params = new URLSearchParams({ url, strategy: device });
  ['performance', 'accessibility', 'best-practices', 'seo'].forEach((c) => params.append('category', c));
  if (key) params.set('key', key);

  let res;
  try {
    res = await fetch(`${API}?${params}`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch (err) {
    throw new Error(err.name === 'TimeoutError'
      ? 'The test took too long. Very slow sites sometimes do this. Please try again.'
      : 'Could not reach Google. Check your internet connection.');
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 429 && !key) {
      throw new Error('Google needs a free key before it will run tests. Open README.txt and follow the 5 steps.');
    }
    throw new Error(friendlyError(res.status, body.error && body.error.message));
  }
  cache.set(`${device}|${url}`, body);
  return body;
}

/* ---------- single test ---------- */

function startWaiting() {
  const status = $('status');
  const bar = $('progress');
  let i = 0;
  status.textContent = WAIT_MESSAGES[0];
  bar.hidden = false;
  bar.classList.remove('run');
  void bar.offsetWidth; // restart the bar animation
  bar.classList.add('run');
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
  status.classList.remove('error');
  const stop = startWaiting();
  try {
    const data = await fetchTest(url, device);
    stop();
    status.textContent = '';
    lastTest = { url, device };
    showReport(summarize(data));
  } catch (err) {
    stop();
    status.textContent = err.message;
    status.classList.add('error');
  } finally {
    button.disabled = false;
    $('switch-device').disabled = false;
  }
}

$('test-form').addEventListener('submit', (e) => {
  e.preventDefault();
  const url = normalizeUrl($('url').value);
  if (!url) {
    $('status').textContent = 'That does not look like a website link. Try something like yourwebsite.com';
    $('status').classList.add('error');
    $('url').focus();
    return;
  }
  $('url').value = url;
  runTest(url, new FormData(e.target).get('device'));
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
  $('ring').dataset.rating = s.rating;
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
    const li = el('li');
    li.append(el('span', `num ${rateScore(x.score / 100)}`, x.score), el('span', null, x.name));
    return li;
  }));

  const shot = $('final-shot');
  shot.closest('figure').hidden = !s.finalShot;
  if (s.finalShot) shot.src = s.finalShot;

  $('filmstrip').replaceChildren(...s.filmstrip.map((f) => {
    const li = el('li');
    const img = el('img');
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

  $('tips').replaceChildren(...(s.tips.length ? s.tips.map(tipItem) : [el('li', 'tip-none', 'Nothing major to fix. Nice work.')]));

  const culprits = $('culprits');
  culprits.replaceChildren();
  if (s.lcpNodes.length) culprits.append(culpritGroup('Your main content is this', 'It is what visitors wait for. Make it load first and keep it small.', s.lcpNodes));
  if (s.shiftNodes.length) culprits.append(culpritGroup('These pieces move while loading', 'Give them a fixed size so the rest of the page stays still.', s.shiftNodes));
  if (!culprits.children.length) culprits.append(el('p', 'note', 'No single piece stands out. Good.'));

  $('weight-note').textContent = `${formatBytes(s.totalBytes)} in ${s.totalRequests} files. Under 2 MB is good for phones.`;
  const maxBytes = Math.max(1, ...s.weight.map((w) => w.bytes));
  $('weight').replaceChildren(...s.weight.map((w) => {
    const li = el('li');
    const bar = el('span', 'bar');
    bar.style.setProperty('--w', `${(w.bytes / maxBytes) * 100}%`);
    li.append(el('span', 'w-label', w.label), bar, el('span', 'w-value', `${formatBytes(w.bytes)} · ${w.count} ${w.count === 1 ? 'file' : 'files'}`));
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
  const li = el('li', 'metric-row');
  li.append(el('span', `dot ${m.rating}`), el('span', 'm-name', m.name), el('span', 'm-value', m.value));
  const label = { good: 'good', ok: 'needs work', poor: 'slow' }[m.rating];
  if (label) li.append(el('span', 'visually-hidden', ` (${label})`));
  if (m.explain) li.append(el('span', 'm-explain', m.explain));
  return li;
}

function tipItem(t) {
  const li = el('li', 'tip');
  li.append(el('p', 'tip-plain', t.plain));
  if (t.savings >= 100) li.append(el('p', 'tip-save', `Could save about ${formatMs(t.savings)}`));
  else if (t.display) li.append(el('p', 'tip-save', t.display));
  const more = el('details', 'tip-more');
  more.append(el('summary', null, 'Technical details for your web developer'), el('p', null, `${t.title}. ${t.detail}`));
  li.append(more);
  return li;
}

function culpritGroup(title, help, nodes) {
  const div = el('div', 'culprit');
  div.append(el('h4', null, title), el('p', 'note', help));
  nodes.forEach((n) => {
    const box = el('div', 'snippet');
    box.setAttribute('data-ui', '');
    if (n.label) box.append(el('p', 'snippet-label', n.label));
    if (n.snippet) {
      const pre = el('pre');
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
    wrap.append(el('p', 'note', 'No timeline available for this test.'));
    return;
  }
  const end = Math.max(...requests.map((r) => r.end));
  requests.forEach((r) => {
    const row = el('div', 'wf-row');
    let name = r.url;
    try { const u = new URL(r.url); name = u.hostname + u.pathname; } catch { /* data: and blob: links stay as they are */ }
    const label = el('span', 'wf-name', name);
    label.title = r.url;
    const track = el('span', 'wf-track');
    const bar = el('span', `wf-bar t-${r.type.toLowerCase()}`);
    bar.style.left = `${(r.start / end) * 100}%`;
    bar.style.width = `${Math.max(0.5, ((r.end - r.start) / end) * 100)}%`;
    track.append(bar);
    row.append(label, el('span', 'wf-type', r.type), track, el('span', 'wf-time', formatMs(r.end - r.start)));
    wrap.append(row);
  });
  wrap.append(el('p', 'wf-axis', `0 s to ${formatMs(end)}`));
}

/* ---------- batch ---------- */

$('batch-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const status = $('batch-status');
  const lines = $('batch-urls').value.split(/\s+/).filter(Boolean);
  const urls = [...new Set(lines.map(normalizeUrl).filter(Boolean))].slice(0, BATCH_LIMIT);
  const skipped = lines.length - urls.length;
  status.classList.remove('error');
  if (!urls.length) {
    status.textContent = 'Paste at least one website link, like yourwebsite.com';
    status.classList.add('error');
    return;
  }
  const device = new FormData(e.target).get('batch-device');
  const body = $('batch-body');
  const button = $('batch-button');
  button.disabled = true;
  $('batch-results').hidden = false;

  const rows = urls.map((url) => {
    const tr = el('tr');
    tr.append(el('td', 'b-url', url), el('td', 'b-score', '…'), el('td', null, ''), el('td', null, ''), el('td', null, ''), el('td'));
    return { url, tr, score: null };
  });
  body.replaceChildren(...rows.map((r) => r.tr));

  let done = 0;
  const progress = () => {
    status.textContent = `${done} of ${urls.length} tested${skipped > 0 ? ` · ${skipped} lines skipped (not links, repeats or over ${BATCH_LIMIT})` : ''}`;
  };
  progress();

  const queue = [...rows];
  const worker = async () => {
    while (queue.length) {
      const row = queue.shift();
      const cells = row.tr.children;
      try {
        const s = summarize(await fetchTest(row.url, device));
        const pick = (name) => (s.metrics.find((m) => m.name === name) || {}).value || 'n/a';
        row.score = s.score;
        cells[1].replaceChildren(el('span', `num ${s.rating}`, s.score));
        cells[2].textContent = pick('Main content appears');
        cells[3].textContent = pick('Page freezes for');
        cells[4].textContent = pick('Things jump around');
        const open = el('button', 'link-button', 'Full report');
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

  // Slowest first; failed tests at the bottom.
  rows.sort((a, b) => (a.score < 0) - (b.score < 0) || a.score - b.score);
  body.replaceChildren(...rows.map((r) => r.tr));
  button.disabled = false;
});

/* ---------- entrances ---------- */

if ('IntersectionObserver' in window) {
  const io = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add('is-in');
        io.unobserve(entry.target);
      }
    });
  }, { threshold: 0.15 });
  document.querySelectorAll('.reveal, .batch, .faq').forEach((n) => io.observe(n));
} else {
  document.querySelectorAll('.reveal, .batch, .faq').forEach((n) => n.classList.add('is-in'));
}
