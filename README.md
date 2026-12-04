# Watch Flipper

Finds watches listed under market price on eBay and r/Watchexchange, alerts your phone,
and keeps every lead in a dashboard you can use from your phone or computer.

- **Bot**: `bot/scan.py` runs on GitHub Actions every 10 minutes (free, because the repo is public).
- **Data**: saved to the `data` branch, encrypted with your passphrase. Anyone can see the code;
  nobody can read your leads, prices or notes without the passphrase.
- **Dashboard**: `docs/index.html`, hosted free on GitHub Pages.
- **Watch list and profit rules**: `config.yml`. Edit it on GitHub and the next scan uses it.

## Setup (about 20 minutes, all free)

Don't paste keys, passwords or tokens into a chat. They go only in GitHub's secret settings (step 5)
and the dashboard unlock screen (step 8).

1. **GitHub**: create a **public**, empty repo called `watch-flipper` (no README, .gitignore or license).
2. **eBay**: register at developer.ebay.com, then Application Keys → create a **Production** keyset.
   If asked about marketplace account deletion notifications, choose to opt out (we store no eBay user data).
   You need the **App ID** and **Cert ID**.
3. **Reddit** (optional): reddit.com/prefs/apps → create app → type *script*, redirect URI `http://localhost`.
   You need the ID (under the app name) and the secret. If Reddit won't give you an app, skip it: eBay works alone.
4. **ntfy**: install the ntfy app, tap +, subscribe to a hard-to-guess topic such as `watchleads-k7q2x9m4`.
5. **Secrets**: repo → Settings → Secrets and variables → Actions → *New repository secret*:

   | Name | Value |
   |---|---|
   | `PASSPHRASE` | Make one up (4+ random words). Save it in a password manager. |
   | `EBAY_APP_ID` | eBay App ID |
   | `EBAY_CERT_ID` | eBay Cert ID |
   | `REDDIT_CLIENT_ID` | Reddit ID (optional) |
   | `REDDIT_CLIENT_SECRET` | Reddit secret (optional) |
   | `NTFY_TOPIC` | your ntfy topic |

6. **Dashboard hosting**: Settings → Pages → *Deploy from a branch* → `main`, folder `/docs` → Save.
   Then Settings → Secrets and variables → Actions → **Variables** tab → `DASHBOARD_URL` =
   `https://YOURNAME.github.io/watch-flipper/`
7. **First run**: Actions tab → *scan* → *Run workflow* (leave "Send a test alert" ticked).
   Your phone should buzz within a minute.
8. **Dashboard token**: github.com/settings/personal-access-tokens → *Generate new token* →
   Only select repositories → `watch-flipper` → Permissions → **Contents: Read and write** → expiry 1 year.
9. **Unlock each device**: open the dashboard link, enter the repo, passphrase and token.
   On a phone, use *Add to Home Screen* so it opens like an app.

## What to expect

- Each model needs 8 price points before it can flag a deal. Popular models get there on the first scan;
  rarer ones take a few days. The *Market prices* tab shows progress.
- Leads found while a model is still warming up appear in the dashboard but don't buzz your phone.
- "Sells for" is 95% of the typical asking price, because asks run high. Profit = sells for − 13% fees − $30 shipping − asking price.
  eBay buys also add ~7% sales tax. Only watches under your $1,400 budget with at least $100 profit are kept.
  Change any of this in `config.yml`. Tip: if you resell on Reddit, Facebook or locally instead of eBay, set
  `fee_rate` to about 0.04 and you will get noticeably more leads.
- 16 models × every 10 minutes ≈ 2,300 eBay searches a day. The free limit is 5,000, so stay under ~30 models.

## Things to know

- **Lose the passphrase and the price history is gone.** Make a new one and the bot starts over.
  (Change `PASSPHRASE`, delete the `data` branch, run *scan*.)
- **The token expires after a year.** The dashboard will ask for a new one.
- GitHub can pause scheduled runs in quiet repos. The bot re-enables itself daily; if alerts stop anyway,
  open Actions → *scan* → *Enable workflow*.
- ntfy alerts are sent in plain text through ntfy.sh. Anyone who guesses your topic name can read them, so keep it random.

## Backups to your own drive (optional)

`tools/backup.ps1` copies the encrypted data branch to a folder, for example on Z:.
Run it by hand or from Windows Task Scheduler:

    powershell -ExecutionPolicy Bypass -File tools\backup.ps1 -Repo YOURNAME/watch-flipper -Dest Z:\watch-flipper-backup

The backup stays encrypted. You still need the passphrase to read it.

## Testing without accounts

    pip install -r requirements.txt
    python tools/sample_listings.py l1.json 1 && python tools/sample_listings.py l2.json 2
    set PASSPHRASE=test
    python bot/scan.py --data testdata --mock l1.json
    python bot/scan.py --data testdata --mock l2.json
    python tools/mock_github.py testdata 8765      # then open http://localhost:8765/?api=/api
