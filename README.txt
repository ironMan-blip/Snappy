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


STEP 2: PUT THE KEY IN
----------------------
  1. Open the file config.js in this folder with TextEdit (right-click > Open With > TextEdit).
  2. Paste the key between the two quote marks, like this:
         const GOOGLE_API_KEY = 'AIzaSy...your key...';
  3. Save.


STEP 3: USE IT
--------------
Double-click index.html. It opens in your browser. Paste a link and click "Check speed".
A test takes 20 to 60 seconds.


PUTTING IT ONLINE (optional, free)
----------------------------------
  1. Go to https://app.netlify.com/drop
  2. Drag this whole folder onto the page. You get a link to share.
  3. Important: your key is visible to anyone who opens the page. In Google's
     Credentials page, edit the key, choose "Websites" under restrictions and
     add your new Netlify address, so nobody else can use up your free tests.

Free limit: about 25,000 tests a day, far more than you need.


WHAT IS IN THIS FOLDER
----------------------
  index.html   the page
  style.css    colours and layout
  app.js       runs the tests and fills in the report
  report.js    turns Google's answer into plain English
  config.js    your Google key
  test/        a self-check for developers (node --test test/report.test.js)

To rename the site, replace the word "Snappy" in index.html.
