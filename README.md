# Depop listing tracker

Every hour, a GitHub Actions bot opens the Depop shop @davidliaison in a headless browser and reads likes, bags and offers for each active listing. It sends them to a small Apps Script in the Reselling Hauls sheet, which updates the **Active Listings** tab. When an item sells, its row is marked Sold, the sold date is filled in, and the last recorded stats stay as the final numbers.

Files:
- `tracker.py`: the bot
- `.github/workflows/tracker.yml`: runs the bot every hour
- `Code.gs`: the script that goes in your Google Sheet (it is not uploaded to GitHub)

## Setup (about 10 minutes)

### Part 1: Put the script in your sheet

1. Open the Reselling Hauls sheet and click **Extensions → Apps Script**.
2. Delete whatever is in the editor, paste in all of `Code.gs`, and click the save icon.
3. In the function menu at the top, pick **testSetup** and click **Run**. Google will ask you to authorize it: choose your account, click **Advanced → Go to (project name)**, then **Allow**. The log should say it found "Active Listings".
4. Click **Deploy → New deployment**. Click the gear next to "Select type" and choose **Web app**. Set:
   - Execute as: **Me**
   - Who has access: **Anyone**
5. Click **Deploy** and copy the **Web app URL** (it ends in `/exec`). You need it in Part 2.

"Anyone" only means the bot can reach the script. The script ignores any request that doesn't carry your secret token, and it can't do anything except update this tab.

### Part 2: Put the bot on GitHub

1. Make a free account at github.com if you don't have one.
2. Click **+ → New repository**, name it `depop-tracker`, choose **Public** (public repos get unlimited free Actions minutes; no secrets are in the code), and click **Create repository**.
3. Click **uploading an existing file**, drag in `tracker.py` and `README.md`, and click **Commit changes**.
4. Click **Add file → Create new file**. In the name box, type exactly `.github/workflows/tracker.yml` (the slashes create the folders). Paste in the contents of `tracker.yml` and click **Commit changes**.
5. Go to **Settings → Secrets and variables → Actions → New repository secret** and add two secrets:
   - Name `SHEET_WEBHOOK_URL`, value: the Web app URL from Part 1
   - Name `SHEET_TOKEN`, value: the TOKEN string near the top of `Code.gs`

### Part 3: Test it

1. Open the **Actions** tab, click **Depop listing tracker** on the left, then **Run workflow**.
2. Wait about 2 minutes. A green check means it worked: open the run, click **track → Update the sheet**, and you should see each listing's stats and `"ok":true`. Check the sheet's "Last checked" column.
3. After that it runs by itself every hour at about :17 past.

## If something goes wrong

- **Red X with "Could not read any listings"**: Depop blocked the bot or didn't load. Nothing in the sheet was changed. If it happens every time, send the run log to Claude.
- **"Wrong token"**: the `SHEET_TOKEN` secret doesn't match TOKEN in `Code.gs`.
- **HTML instead of JSON in the response**: the Web app URL is wrong, or access isn't set to "Anyone".
- **You edit `Code.gs` later**: click **Deploy → Manage deployments → edit (pencil) → Version: New version → Deploy**, or the old code keeps running.
- **Pausing the bot**: Actions tab → Depop listing tracker → **⋯ → Disable workflow**. GitHub also pauses scheduled runs after 60 days with no activity in the repo; it emails you first, and one click turns it back on.
