SNAPPY: A PLAIN-ENGLISH WEBSITE SPEED TEST
==========================================

Paste a link, get a report: speed score, what slows the page down, what to fix.
The test itself runs on Google's free PageSpeed Insights service.


STEP 1: GET A FREE GOOGLE KEY (one time, about 5 minutes)
---------------------------------------------------------
Google will not run tests without a key. It is free.

  1. Open https://console.cloud.google.com and sign in with any Google account.
  2. At the top, click the project picker, then "New project". Name it anything. Click Create.
  3. In the search bar at the top, type "PageSpeed Insights API", open it, click "Enable".
  4. Go to "APIs & Services" > "Credentials" > "Create credentials" > "API key".
  5. Copy the key it shows you (a long line of letters and numbers).


STEP 2: SAVE YOUR KEY (one time)
--------------------------------
Make a file named .env in this folder with one line (your key after the =):

     GOOGLE_API_KEY=AIzaSy...your key...


STEP 3: RUN IT
--------------
You need Python 3.9 or later (macOS: type python3 in Terminal to check).
Open Terminal in this folder and run:

     ./start.sh

The first run installs what Snappy needs (one time). Then open http://localhost:8000 in your browser. Paste a link and click "Check speed".
A test takes 20 to 60 seconds. Press Ctrl+C in Terminal to stop Snappy.

Tablet and small-phone tests run on your own computer instead of Google. They need
Node.js (https://nodejs.org) and Google Chrome installed; ./start.sh sets up the rest.
Phone and computer tests work without them.

OPTIONAL: TEST FROM OTHER PLACES
Want to see how fast your site is from, say, Tokyo? Run a second copy of Snappy on a
server in Tokyo, with WORKER_TOKEN=some-long-secret in its .env. Then add to this
folder's .env the same WORKER_TOKEN line and:

     REGIONS=Tokyo=https://your-tokyo-server.example.com

A "Test it from" choice then appears on the page. README.md has the details.

Your key stays on your computer (or server). Visitors never see it.
Free limit: about 25,000 tests a day, far more than you need.


WHAT IS IN THIS FOLDER
----------------------
  backend/       the server: app.py serves the page, runners.py runs the tests,
                 report.py turns Google's answer into plain English
  frontend/      the page (index.html, style.css, app.js)
  backend/test/  a self-check for developers (.venv/bin/python -m unittest discover backend/test)

To rename the site, replace the word "Snappy" in frontend/index.html.
