# Snappy

A plain-English website speed test. Paste a link and you get a report: a speed score, what slows the page down, and what to fix first.

Snappy is a small Python (Flask) app. The server calls Google's free on [PageSpeed Insights API](https://developers.google.com/speed/docs/insights/v5/get-started), which runs Lighthouse, and rewrites Google's answer in words that people who are not developers can understand.

> For non-technical setup steps, see [`README.txt`](README.txt). The app's error messages point users to that file.

---

## Features

**Single-page test** (`#test`)
- Accepts `example.com`, `www.example.com/page` or a full `http(s)://` link. Snappy adds the scheme itself and rejects input that is not a link.
- Tests on a **phone** (default), **computer**, **tablet** (800×1280, Android tablet) or **small phone** (360×640). After a report, one button per other device re-runs the test on it.
- Phone and computer run on Google's API. Google offers only those two, so tablet and small phone run [Lighthouse](https://github.com/GoogleChrome/lighthouse) on the Snappy server itself (`npm install` and Google Chrome needed, at most 2 at once). These reports have no real-visitor data, and their numbers depend on the server's own connection and CPU.
- **Test locations** (optional): pick where the test runs from, e.g. Tokyo or Frankfurt. Each location is another copy of Snappy (a *worker*) on a server in that place; it runs Lighthouse there for any device. Region reports have no real-visitor data. The picker shows only when the server has `REGIONS` set (see *Test locations* below).
- Shows rotating "what is happening" messages and a progress bar while it waits. A test takes 20–60 s. Snappy stops waiting after 120 s.
- The server keeps results in memory (keyed by `device|url`, or `device|region|url`), for up to 1 hour (at most 500 reports, oldest dropped first), so it does not test a page twice in that time. Each visitor (an IPv4 address, or an IPv6 /56) may start 100 new tests an hour and run 2 batch tests at once.

**Report** (`#report`)
| Section | What it shows |
|---|---|
| Score ring + verdict | Performance score 0–100: good ≥ 90, okay 50–89, poor < 50. |
| Subscores | Accessibility ("Easy for everyone to use"), Best practices ("Built the safe, modern way"), SEO ("Easy for Google to find"). |
| Final screenshot | The page as it looked when it finished loading. |
| Filmstrip | Screenshots taken during the load. |
| Key numbers (lab) | Main content appears (LCP), First thing appears (FCP), Page looks complete (Speed Index), Page freezes for (TBT), Things jump around (CLS), Server answers in (TTFB). |
| Real visitors (field) | Chrome UX Report data from the last 28 days (LCP, INP, CLS, FCP, TTFB), when the site has enough traffic. If the page has no data of its own, Snappy shows the whole site's data instead. |
| What to fix first | Up to 8 failing Lighthouse checks, sorted by time saved. About 40 known checks have plain-English text. Unknown checks show Lighthouse's own title. |
| The parts we found | The main content element (LCP) and the elements that move (layout shifts), with HTML snippets. |
| Page weight | Download size and file count by type (images, scripts, fonts…). |
| Loading timeline | A waterfall of the first 30 network requests. |
| Third parties | Up to 10 outside companies (ads, analytics, chat) with their size and the time they block the page. |

**Devices** (flags in `DEVICE_FLAGS`, `backend/runners.py`)
| Device | Screen | Runs on | Real-visitor data |
|---|---|---|---|
| Phone (`mobile`) | Lighthouse's default phone (412×823) | Google's API | Yes |
| Computer (`desktop`) | 1350×940, Lighthouse desktop preset | Google's API | Yes |
| Tablet (`tablet`) | 800×1280, 2× density, Android tablet user agent (no "Mobile", so sites serve their tablet layout) | Snappy server | No |
| Small phone (`small-phone`) | 360×640, 2× density | Snappy server | No |

Phone, tablet and small phone use Lighthouse's phone throttling (slow 4G, slowed CPU). Computer uses the faster desktop throttling. Tablet and small-phone scores depend on the server's hardware, so do not compare them directly with phone or computer scores.

**Batch test** (`#batch`)
- Tests up to **50** links (one per line), **3 at a time**.
- Skips repeated lines and tells you how many it skipped. Lines that are not links show as failed rows.
- Sorts the results slowest first, with failed tests at the bottom. Each row has a "Full report" button.

**Also on the page:** a "How it works" section, an FAQ, and entrance animations on scroll (through `IntersectionObserver`, with a fallback for browsers that do not have it).

---

## Getting started

### 1. Get a free Google API key
Google usually refuses tests sent without a key (HTTP 429).

1. Open <https://console.cloud.google.com> and create a project.
2. Enable **PageSpeed Insights API**.
3. Go to **APIs & Services → Credentials → Create credentials → API key**.

The free quota is about 25,000 tests a day.

### 2. Install and run
You need Python 3.9 or later.

Put `GOOGLE_API_KEY=...` in `.env`, then run `./start.sh`. On first run it creates `.venv` and installs the requirements. Or do it by hand:

```sh
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
GOOGLE_API_KEY='AIzaSy...' .venv/bin/python backend/app.py   # then open http://localhost:8000
```

Set `PORT` to use another port.

For tablet and small-phone tests, also run `npm install` (Node 22+) and have Google Chrome installed. `start.sh` runs `npm install` for you when `npm` is there. Set `CHROME_PATH` if Chrome is not in the usual place.

---

## Deploying

Run `app.py` on any host that runs Python (for production, put it behind a WSGI server such as gunicorn: `gunicorn --chdir backend --workers 1 --threads 64 app:app`). Set `GOOGLE_API_KEY` as an environment variable.

Keep **one** worker process: the report cache and every limit (tests at once, tests per visitor, batches per visitor) live in that process's memory, so N workers would allow N times as much. Use threads for more visitors at once; a batch test keeps its connection open until every link is tested.

Behind a reverse proxy (nginx, a load balancer), set `TRUSTED_PROXIES` to the number of proxies in front of Snappy, usually `1`. Otherwise every visitor arrives from the proxy's address and shares one hourly allowance. Leave it unset when visitors connect directly, or they could fake their address with an `X-Forwarded-For` header.

The key stays on the server and never reaches the browser.

Tablet and small-phone tests open visitors' links in the server's own Chrome. Every connection that Chrome makes (redirects, frames and files included) goes through a proxy in `egress.py` that refuses private addresses, including NAT64 and 6to4 addresses that wrap one. On a public server, also block outgoing traffic to private networks with the firewall, as a second layer.

### Test locations (optional)
Google always tests from its own computers, so to test from another place you run Snappy there too:

1. On each remote server (e.g. a small cloud VM in Tokyo): install Snappy with `npm install` and Google Chrome, set `WORKER_TOKEN=<a long random secret>`, and serve it over **https**. The `GOOGLE_API_KEY` is not needed there.
2. On the main server: set the same `WORKER_TOKEN` and `REGIONS="Tokyo=https://tokyo.example.com,Frankfurt=https://fra.example.com"`.

The main server sends `POST /api/lighthouse` with `Authorization: Bearer <WORKER_TOKEN>` to the worker, then summarizes the answer itself. Entries that are not `https://` (except `http://localhost`, `http://127.0.0.1` and `http://[::1]`) are skipped, because the token travels with each test; so are malformed links and a name used twice (the first one is kept). Each worker runs at most 2 tests at once (`LOCAL_MAX` in `runners.py`). Firewall workers from private networks, as for tablet tests.

---

## Project structure

```
.
├── backend/
│   ├── app.py          Flask server: routes, report cache, per-visitor limits, batch stream
│   ├── runners.py      Runs one test: Google's API, local Lighthouse, or a region worker
│   ├── egress.py       Public-only proxy for the local Chrome (blocks private addresses)
│   ├── config.py       Settings from the environment and .env (key, token, regions, trusted proxies)
│   ├── report.py       Pure logic: Google's answer → plain-English summary
│   ├── requirements.txt  Flask
│   └── test/           unittest tests: test_app.py, test_egress.py, test_report.py
├── frontend/
│   ├── index.html      Page markup: hero/test form, report, batch, how it works, FAQ
│   ├── tailwind.css    Tailwind CSS v4 source: tokens, plus named components (@utility) for repeated class sets
│   ├── style.css       Built from tailwind.css (do not edit; run npm run build:css)
│   └── app.js          View only: calls the API and renders the fields it gets back
├── .env                GOOGLE_API_KEY (optional, git-ignored)
└── README.txt          Setup guide for non-technical users
```

### Flow

```mermaid
flowchart LR
    Browser[frontend/app.js] -- "GET /api/report?url&device&region<br>POST /api/batch" --> App[app.py]
    App -- normalize_url / summarize --> Report[report.py]
    App --> Runners[runners.py]
    Runners -- "phone, computer + key" --> PSI[Google PageSpeed v5]
    Runners -- "tablet, small phone" --> LH[local Lighthouse + Chrome] -- via --> Egress[egress.py]
    Runners -- "region" --> Worker[remote Snappy worker]
    App -- "JSON summary or {error}" --> Browser
```

### `GET /api/report?url=…&device=mobile|desktop|tablet|small-phone[&region=Name]`
`region` is optional and must be a name from `REGIONS`; then the test runs on that worker and `meta` ends with "from Name". Returns the summary JSON `{ url, device, otherDevices: [{ device, label }], meta, fetchTime, score, scoreLabel, rating, verdict, subscores, metrics, field, filmstrip, finalShot, tips, tipsNote, culprits, culpritsNote, weight, weightNote, requests, timelineEnd, timelineNote, thirdParties }`, or `{ error }` with a plain-English message: 400 for a bad link, device or region, 429 over the visitor limit, 503 when busy, 502/504 for Google failures and timeouts (120 s). Every value is ready to show: ratings, formatted times and sizes, sentences, bar percentages, the `?` for a missing score and the empty-state notes (`tipsNote`, `culpritsNote`, `timelineNote`, `''` when the list has items) are all computed on the server.

### `POST /api/batch` with `{ "urls": "one link per line", "device": "mobile|desktop|tablet|small-phone", "region": "optional name" }`
Dedupes the lines, keeps the first 50, tests 3 at a time through the same cache and limits as `/api/report`, and streams NDJSON: one `{ status, rows }` line at the start and after each finished test. Rows are `{ input, pending }`, `{ input, error }` or `{ input, score, scoreLabel, rating, lcp, tbt, cls }`; the last line is sorted slowest first, failed at the bottom.

### `GET /api/regions`
The names from `REGIONS`, e.g. `["Tokyo", "Frankfurt"]`; `[]` when location tests are off.

### `POST /api/lighthouse` (workers only)
Needs `WORKER_TOKEN` set (404 otherwise) and `Authorization: Bearer <WORKER_TOKEN>` (403 otherwise). Body `{ url, device }`. Runs Lighthouse on this machine and returns `{ lighthouseResult }`, or `{ error }` with the same statuses as `/api/report`.

### `report.py` (pure, testable)
| Function | Purpose |
|---|---|
| `summarize(psi, device, region)` | Turns a raw PageSpeed v5 answer into the summary above. Raises `ValueError` if the answer is broken. |
| `normalize_url(input)` | Returns a full `https://…` URL, or `None` if the input is not a link. |
| `friendly_error(status, message)` | Turns HTTP and Lighthouse errors into plain-English messages. |
| `rate_score(score)` | Lighthouse score 0–1 → `good` / `ok` / `poor` / `none`. |
| `rate_server(ms)` | TTFB bands from web.dev: ≤ 800 ms good, ≤ 1800 ms ok, otherwise poor. |
| `format_ms`, `format_bytes` | Formatting (`1.2 s`, `340 ms`, `1.4 MB`, `12 KB`). |
| `batch_row(summary)` | One summary → a batch-table row (`score`, `rating`, `lcp`, `tbt`, `cls`). |
| `collect_nodes(details)` | Finds every page element that an audit mentions, however deeply nested. |

Tips with plain-English text come from the `PLAIN_TIPS` map (old audit IDs and Lighthouse 12 `*-insight` IDs). To support a new check, add a line to the map.

`frontend/app.js` holds no logic beyond rendering: it maps ratings to colour classes, formats the test time in the visitor's own time zone, shows the wait messages, and words the errors only the browser can see (offline, timed out).

---

## Security notes

- The page puts everything from Google on the page with `textContent`, never as HTML.
- Screenshot data is kept only if it is a base64 `data:image/jpeg|png|webp` URI. Other values, such as `javascript:` URLs, are dropped.
- Lighthouse's markdown links are removed from check descriptions.
- The API key lives only in the server's environment. The server serves only files in `frontend/`.

---

## Tests

```sh
.venv/bin/python -m unittest discover backend/test   # needs Flask, so use the venv
```

The tests cover `summarize`, `normalize_url`, `friendly_error` and the formatters, using a trimmed-down Lighthouse 12 answer. `test_app.py` covers caching, limits, the batch stream, region tests and the worker token; `test_egress.py` covers the public-only proxy. Current status: **44/44 passing**. `frontend/app.js` has no automated tests.

---

## Customising

- **Name:** replace "Snappy" in `frontend/index.html`.
- **Colours and layout:** Tailwind utility classes in `frontend/index.html` and `frontend/app.js`; tokens in `frontend/tailwind.css`. Rebuild with `npm install && npm run build:css` (or `npm run watch:css` while editing).
- **Batch, cache and visitor limits:** `BATCH_LIMIT`, `BATCH_PARALLEL`, `BATCH_WAIT_S`, `BATCH_OPEN_MAX`, `CACHE_MAX`, `CACHE_TTL_S`, `IP_LIMIT`, `IP_WINDOW_S`, `MAX_RUNNING` in `app.py`. Proxy count: `TRUSTED_PROXIES` env var. Test timeout: `TIMEOUT_S` in `runners.py`.
- **Wording:** `LAB_METRICS`, `FIELD_METRICS`, `SUBSCORES`, `PLAIN_TIPS`, `VERDICTS` and the other text in `summarize` in `report.py`.

---

## Limits

- Scores vary a few points from one run to the next. Run the test 2–3 times and use the middle result.
- Small sites often have no real-visitor (field) data.
- Snappy tells you what to fix. It cannot change the site for you.
- It tests the website, not your own internet connection. The test runs on Google's computers, or on your own workers for location tests.
