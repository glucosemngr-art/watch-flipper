# Watch Flipper

Finds watches listed under market price on eBay (Buy It Now, plus auctions in their last 30 minutes), alerts your phone,
and keeps every lead in a dashboard you can use from your phone or computer.

- **Bot**: `bot/scan.py` runs on GitHub Actions every 10 minutes (free, because the repo is public).
- **Data**: saved to the `data` branch as plain files. The repo is public, so anyone who finds it can
  read your leads, prices and notes. (Optional: add a `PASSPHRASE` secret before the first scan to encrypt it.)
- **Dashboard**: `docs/index.html`, hosted free on GitHub Pages.
- **Watch list and profit rules**: `config.yml`. Edit it on GitHub and the next scan uses it.

## Setup (about 20 minutes, all free)

Don't paste keys, passwords or tokens into a chat. They go only in GitHub's secret settings (step 4)
and the dashboard's Sync devices screen (step 8).

1. **GitHub**: create a **public**, empty repo called `watch-flipper` (no README, .gitignore or license).
2. **eBay**: register at developer.ebay.com, then Application Keys → create a **Production** keyset.
   If asked about marketplace account deletion notifications, choose to opt out (we store no eBay user data).
   You need the **App ID** and **Cert ID**.
3. **ntfy**: install the ntfy app, tap +, subscribe to a hard-to-guess topic such as `watchleads-k7q2x9m4`.
4. **Secrets**: repo → Settings → Secrets and variables → Actions → *New repository secret*:

   | Name | Value |
   |---|---|
   | `EBAY_APP_ID` | eBay App ID |
   | `EBAY_CERT_ID` | eBay Cert ID |
   | `NTFY_TOPIC` | your ntfy topic |

5. **Dashboard hosting**: Settings → Pages → *Deploy from a branch* → `main`, folder `/docs` → Save.
   Then Settings → Secrets and variables → Actions → **Variables** tab → `DASHBOARD_URL` =
   `https://YOURNAME.github.io/watch-flipper/`
6. **First run**: Actions tab → *scan* → *Run workflow* (leave "Send a test alert" ticked).
   Your phone should buzz within a minute.
7. **Open the dashboard**: `https://YOURNAME.github.io/watch-flipper/` opens straight to your leads, nothing to enter.
   On a phone, use *Add to Home Screen* so it opens like an app. Statuses and notes save on that device.
8. **Optional, share notes between devices**: make a token at github.com/settings/personal-access-tokens →
   Only select repositories → `watch-flipper` → Permissions → **Contents: Read and write** → expiry 1 year.
   In the dashboard tap **Sync devices** and paste it, once per device.

## What to expect

- Each model needs 8 prices before it can flag a deal. The first scan pulls up to 200 live eBay listings per model,
  so almost every model is ready within 10 minutes. Rare ones with few listings take longer. The Stonks tab shows progress.
- Leads found while a model is still warming up appear in the dashboard but don't buzz your phone.
- "Sells for" is 95% of the typical asking price, because asks run high. Profit = sells for − 13% fees − $30 shipping − asking price.
  eBay buys also add 6% Michigan sales tax. Only watches under your $1,400 budget with at least $100 profit are kept.
  Change any of this in `config.yml`. Tip: if you resell on Reddit, Facebook or locally instead of eBay, set
  `fee_rate` to about 0.04 and you will get noticeably more leads.
- **Auctions**: every scan also checks eBay auctions ending in the next 30 minutes. If the current bid is still
  low enough for $100+ profit, you get an urgent alert with the most you should bid. Bid in the last minute.
  GitHub sometimes starts scans a few minutes late, so an auction can occasionally slip through.
- 27 Buy It Now searches + 4 auction searches every 10 minutes ≈ 4,460 eBay searches a day.
  The free limit is 5,000, so add at most 2-3 more models.

## Things to know

- **Your data is public.** Don't put anything in notes you wouldn't want strangers to see.
- **The token expires after a year.** The dashboard will ask for a new one.
- GitHub can pause scheduled runs in quiet repos. The bot re-enables itself daily; if alerts stop anyway,
  open Actions → *scan* → *Enable workflow*.
- ntfy alerts are sent in plain text through ntfy.sh. Anyone who guesses your topic name can read them, so keep it random.

## Backups to your own drive (optional)

`tools/backup.ps1` copies the data branch to a folder, for example on Z:.
Run it by hand or from Windows Task Scheduler:

    powershell -ExecutionPolicy Bypass -File tools\backup.ps1 -Repo YOURNAME/watch-flipper -Dest Z:\watch-flipper-backup


## Testing without accounts

    pip install -r requirements.txt
    python tools/sample_listings.py l1.json 1 && python tools/sample_listings.py l2.json 2
    set PASSPHRASE=test
    python bot/scan.py --data testdata --mock l1.json
    python bot/scan.py --data testdata --mock l2.json
    python tools/mock_github.py testdata 8765      # then open http://localhost:8765/?api=/api
