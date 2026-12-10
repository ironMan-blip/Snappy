# Snappy

A plain-English website speed test. Paste a link and you get a report: a speed score, what slows the page down, and what to fix first.

Snappy is a static site with no build step, no server and no dependencies. The test runs on Google's free [PageSpeed Insights API](https://developers.google.com/speed/docs/insights/v5/get-started), which runs Lighthouse. Snappy rewrites Google's answer in words that people who are not developers can understand.

> For non-technical setup steps, see [`README.txt`](README.txt). The app's error messages point users to that file.

---

## Features

**Single-page test** (`#test`)
- Accepts `example.com`, `www.example.com/page` or a full `http(s)://` link. Snappy adds the scheme itself and rejects input that is not a link.
- Tests on a **mobile** (default) or **desktop** device. After a report, one button re-runs the test on the other device.
- Shows rotating "what is happening" messages and a progress bar while it waits. A test takes 20–60 s. Snappy stops waiting after 120 s.
- Keeps results in memory (keyed by `device|url`), so it does not fetch a page twice in the same session.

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

**Batch test** (`#batch`)
- Tests up to **50** links (one per line), **3 at a time**.
- Skips repeated links and lines that are not links, and tells you how many it skipped.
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

### 2. Add the key
Edit `config.js`:

```js
const GOOGLE_API_KEY = 'AIzaSy...';
```

### 3. Run it
Open `index.html` in a browser. You do not need a server. To serve it locally:

```sh
python3 -m http.server 8000   # then open http://localhost:8000
```

---

## Deploying

You can host it on any static host. Example: drag the folder onto <https://app.netlify.com/drop>.

**Security:** anyone who opens the page can see the key in `config.js`. In Google Cloud Credentials, restrict the key to **Websites** and add your deployed domain. Without this, other people can use up your quota.

---

## Project structure

```
.
├── index.html          Page markup: hero/test form, report, batch, how it works, FAQ
├── style.css           All styling and animations
├── config.js           GOOGLE_API_KEY (empty by default)
├── report.js           Pure logic: Google's answer → plain-English summary (no DOM)
├── app.js              Browser logic: API calls, waiting state, report rendering, batch queue
├── test/
│   └── report.test.js  Node tests for report.js
├── README.txt          Setup guide for non-technical users
└── .taste-skill/       Design direction ("The product performs") and screenshots from the design inspection
```

The scripts load in this order: `config.js` → `report.js` → `app.js`. They are plain global scripts, not modules. At the end of `report.js` there is a `module.exports` guard, so Node can `require` the file.

### Class diagram

The project has no JS classes. Each box below is one file (or the data it passes around).

```mermaid
classDiagram
    direction LR

    class IndexHtml {
        <<index.html>>
        #test form: url, device, status, progress
        #report: ring, subscores, filmstrip, metrics, field, tips, culprits, weight, waterfall, third
        #batch form: batch-urls, batch-device, batch-body
        #how, #faq
    }
    class Config {
        <<config.js>>
        +GOOGLE_API_KEY string
    }
    class Report {
        <<report.js · pure, no DOM>>
        LAB_METRICS
        FIELD_METRICS
        SUBSCORES
        PLAIN_TIPS
        +summarize(psi) Summary
        +normalizeUrl(input) string|null
        +friendlyError(status, message) string
        +rateScore(score) string
        +rateServer(ms) string
        +formatMs(ms) string
        +formatBytes(bytes) string
        +collectNodes(details) Node[]
        +verdict(rating) string
        -safeImage(data) string|null
        -tipSavings(audit) number
        -firstNodes(audits, ids, limit) Node[]
    }
    class App {
        <<app.js · browser>>
        API, TIMEOUT_MS = 120000
        BATCH_LIMIT = 50, BATCH_PARALLEL = 3
        cache Map of device|url to psi
        lastTest url, device
        +fetchTest(url, device) psi
        +runTest(url, device)
        +showReport(summary)
        -startWaiting() stop
        -metricRow(m)
        -tipItem(t)
        -culpritGroup(title, help, nodes)
        -renderWaterfall(requests)
        -batchSubmit() worker pool
    }
    class Summary {
        <<summarize() output>>
        url, device, fetchTime
        score, rating, subscores
        metrics, field, filmstrip, finalShot
        tips, lcpNodes, shiftNodes
        weight, totalBytes, totalRequests
        requests, thirdParties
    }
    class PageSpeedAPI {
        <<external · Google PSI v5>>
        runPagespeed(url, strategy, category, key)
    }
    class ReportTest {
        <<test/report.test.js>>
        node --test
    }

    IndexHtml --> Config : loads 1st
    IndexHtml --> Report : loads 2nd
    IndexHtml --> App : loads 3rd
    App ..> Config : reads key
    App --> PageSpeedAPI : fetch
    App ..> Report : uses
    Report --> Summary : creates
    App ..> IndexHtml : renders into
    ReportTest ..> Report : tests
```

### `report.js` (pure, testable)
| Export | Purpose |
|---|---|
| `summarize(psi)` | Turns a raw PageSpeed v5 answer into `{ url, device, fetchTime, score, rating, subscores, metrics, field, filmstrip, finalShot, tips, lcpNodes, shiftNodes, weight, totalBytes, totalRequests, requests, thirdParties }`. Throws an error if the answer is broken. |
| `normalizeUrl(input)` | Returns a full `https://…` URL, or `null` if the input is not a link. |
| `friendlyError(status, message)` | Turns HTTP and Lighthouse errors into plain-English messages (quota used up, bad key, API not enabled, site cannot be reached, Google service error). |
| `rateScore(score)` | Lighthouse score 0–1 → `good` / `ok` / `poor` / `none`. |
| `rateServer(ms)` | TTFB bands from web.dev: ≤ 800 ms good, ≤ 1800 ms ok, otherwise poor. Lighthouse itself only gives pass or fail. |
| `formatMs`, `formatBytes` | Formatting for display (`1.2 s`, `340 ms`, `1.4 MB`, `12 KB`). |
| `collectNodes(details)` | Finds every page element that an audit mentions, however deeply Lighthouse nested it. |
| `verdict(rating)` | The one-line verdict for a rating. |

Tips with plain-English text come from the `PLAIN_TIPS` map. That map covers the old audit IDs and also the newer Lighthouse 12 `*-insight` IDs. To support a new check, add a line to the map.

### `app.js` (browser)
- `fetchTest(url, device)` calls `runPagespeed` with all four categories, the key (if one is set) and a 120 s timeout. It caches successful answers.
- `runTest` and `showReport` handle the single test. The batch form handler runs a small worker pool (`BATCH_PARALLEL = 3`).

---

## Security notes

- Snappy puts everything from Google on the page with `textContent` and never as HTML. This includes page titles, URLs and HTML snippets.
- Screenshot data is used only if it is a base64 `data:image/jpeg|png|webp` URI (`safeImage`). Snappy drops any other value, for example `javascript:` URLs.
- Snappy removes Lighthouse's markdown links from check descriptions.
- The API key is public on the client side. Restrict it by referrer (see [Deploying](#deploying)).

---

## Tests

You need Node 18 or later. No install is needed.

```sh
node --test test/report.test.js
```

The tests cover `summarize` (scores, metrics, field data, how tips are filtered and sorted, safe images, culprits, weight, timeline, third parties, rejection of broken answers), `normalizeUrl`, `friendlyError` and the formatters. They use a trimmed-down Lighthouse 12 answer as a fixture. Current status: **7/7 passing**.

`app.js` has no automated tests. Check it by hand in a browser.

---

## Customising

- **Name:** replace "Snappy" in `index.html`.
- **Colours and layout:** `style.css`.
- **Batch limits and timeout:** `BATCH_LIMIT`, `BATCH_PARALLEL`, `TIMEOUT_MS` at the top of `app.js`.
- **Wording:** metric names and explanations are in `LAB_METRICS`, `FIELD_METRICS` and `SUBSCORES`. Tip text is in `PLAIN_TIPS`. All of these are in `report.js`.

---

## Limits

- Scores vary a few points from one run to the next. Run the test 2–3 times and use the middle result.
- Small sites often have no real-visitor (field) data.
- Snappy tells you what to fix. It cannot change the site for you.
- It tests the website, not your own internet connection. The test runs on Google's computers.
