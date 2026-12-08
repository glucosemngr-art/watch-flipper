# LowBuy

Finds watches listed under market price on eBay (Buy It Now, plus auctions in their last 30 minutes), alerts your phone,
and keeps every lead in a dashboard you can use from your phone or computer.

- **Bot**: `bot/scan.py` runs on GitHub Actions every 10 minutes (free, because the repo is public).
- **Data**: saved to the `data` branch as plain files. The repo is public, so anyone who finds it can
  read your leads, prices and notes. (Optional: add a `PASSPHRASE` secret before the first scan to encrypt it.)
- **Dashboard**: `docs/index.html`, hosted free on GitHub Pages.
- **Watch list and profit rules**: `config.yml`. Edit it on GitHub and the next scan uses it.
- **Goals and what's next**: [ROADMAP.md](ROADMAP.md).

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
- "Sells for" starts as 85% of the typical asking price, because asks run high. Once a model has 5+ **probable sales**
  (Buy It Now listings that disappeared from a full search before expiring, not counting relists), it switches to
  95% of those instead. Probable sales include some listings the seller ended, so they aren't true sold prices.
- Profit = sells for − eBay's watch fees (15% up to $1,000, 6.5% above, + $0.40, charged on the total incl. the
  buyer's ~7% sales tax) − $30 shipping − asking price − 6% Michigan sales tax on your buy. Only
  watches up to $150,000 with at least $100 and 8% profit are kept; your phone only buzzes for deals under $5,000
  (alert_budget). Luxury models (Rolex, Omega, AP, Patek, Cartier...) are at the end of the list. Change any of this in `config.yml`.
- eBay allows 5,000 calls a day (reset at midnight Pacific). Detail lookups for the OEM check only use calls
  that today's remaining scans won't need.
- **Timing**: GitHub skips many scheduled runs, so each run scans every 10 minutes for ~5.5 hours and then starts the next run itself. An hourly schedule restarts the chain if it ever breaks. Starting the workflow by hand replaces the running loop.
- **Auctions**: every scan also checks eBay auctions ending in the next 30 minutes. If the current bid is still
  low enough for $100+ profit, you get an urgent alert with the most you should bid. Bid in the last minute.
  GitHub sometimes starts scans a few minutes late, so an auction can occasionally slip through.
- **More models than calls**: the bot spreads the free 5,000 daily calls over the day by itself. Each scan searches
  the models that waited longest (~25 per scan), so with ~50 models each one is checked about every 20 minutes.
  Add as many models as you like. To check everything every 10 minutes, apply for a higher limit with eBay's free
  Application Growth Check (developer.ebay.com, under your app's API call limits) and raise `daily_call_limit`.
- **Sellers abroad**: Buy It Now listings from sellers that ship to the US are included (most Japan-market Seikos are
  in Japan). Their profit counts an estimated 20% for duty and import fees (`import_rate`) instead of sales tax, and
  the lead says where it ships from. Prices from abroad count toward a model's market at their landed cost (price +
  import fees), so a lead has to be cheap compared with what a US buyer could import one for.
- **Junk filter**: `exclude` in config.yml only skips listings that are clearly not a whole watch ("strap for…",
  "bezel insert", "dial only"). The Market tab shows, per model, how many listings eBay returned and how many were kept.
- **Factory photos**: models without one saved in config.yml use eBay's catalog stock photo (the maker's press photo
  sellers attach) as soon as the bot sees one, labelled "Stock photo (eBay catalog)".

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

## OEM / originality check

Each lead gets an OEM check (up to 6 listings per scan):

- **Text cross-check:** the listing's eBay fields (Reference Number, Movement, Modified Item) plus the title and description are compared against the model in `config.yml` (`movement`, `refs`, `wrong`). A quartz PRX listed as a Powermatic, an SKX with sapphire/NH35, or a wrong reference shows as **Doesn't match this model**.
- **How to spot a real one:** a per-model checklist (`tells`) and a link to factory photos for that reference.

These checks only see what the seller shows and writes. Ask for caseback photos and a seconds-hand video before you buy.

## Lookup (photo or keywords)

The dashboard's **Lookup** tab identifies a watch and prices what's on eBay right now.

1. Tap the photo box to take or pick up to 4 photos (front, back, clasp...), add keywords if you know them (brand, model, reference), tap **Look up**.
2. GitHub runs `.github/workflows/lookup.yml`, which uses eBay's image search to find similar listings, works out the model
   (a tracked model if it matches one, otherwise brand + most common reference), then searches eBay and shows profit and
   max buy price for each listing with the same fee and tax math as the scanner.
3. Takes about a minute. Needs the dashboard token, with **Contents: Read and write** on this repo.

The photo is uploaded to the `data` branch as `lookup/req-<id>.json` and deleted as soon as the lookup finishes.
The last 20 results are kept in `lookup/`. Everything here is free: no paid AI.

**Is it real?** Under each result, open *Is it real? Compare* to see your photo next to the stock photo (or the closest eBay match) and a checklist of what to check: the model's own tells for tracked models, plus dial print, caseback, logos and serial. Not proof: for real money, have a watchmaker open the case.

**Lot (Facebook lots):** tick *Lot*, add one photo per watch (up to 10). eBay's photo search names each watch and prices it. You get what each one nets after eBay fees and shipping and the most to pay for the whole lot (70% of what they net, leaving room for profit and duds). Watches over $1,500 are listed but left out of the lot price, since they're often fakes in a Facebook lot.

## Demand (popularity)

Every model gets a demand score (0-100) from what the bot sees on eBay: how many sell a week, how many days a sold
listing was up, what share of listings sell each week, how many bids its auctions get, and how steady its prices are.

- **High demand** (80+) and **Steady demand** (55+) models send phone alerts.
- **Low demand** models need 2x the minimum profit to count as a lead, and don't alert. They still show on the dashboard.
- **Still learning**: fewer than 4 probable sales seen so far. It fills in as the bot watches longer.
- Dashboard: sort by "Safest", and see each model's score on the Market tab.
- Sales are "probable": a listing that disappears may have been ended by the seller. Scores get more reliable over
  the first couple of weeks.

## Japan sourcing

Japan has a huge, well-kept used-watch market (Yahoo Auctions, Mercari) and a weak yen. Every model has a **Japan 🇯🇵** button (Market tab, and in each lead's details). It opens:

- **Search links**: Yahoo Auctions and Mercari through Buyee or ZenMarket (English, they buy and ship for you), plus Yahoo's *sold* prices and the Japanese sites directly.
- **"Buy under ¥…"**: the most you can pay in Japan and still make your minimum profit selling here.
- **A yen calculator**: type a price and it adds the proxy fee (¥800), shipping inside Japan (¥1,200), ~$60 international shipping, 15% US duty and ~$25 customs/brokerage, at today's exchange rate, and shows your profit against the US price.

All of these costs are set in `config.yml` (`japan`, `import_rate`, `import_fixed`). The bot doesn't scan Japanese sites automatically: Mercari has no public API, and Yahoo Auctions data needs a third-party service with its own key. Tip: 箱 = box, 保証書 = warranty card / papers.

## Watch only (no box or papers)

The bot reads eBay's "With Original Box" / "With Papers" fields and the title. A watch-only lead is priced against other watch-only listings (once there are enough of them), and its details show:

- how much more a full set sells for (estimated as 8% until there's data),
- what an original box for that brand costs on eBay (checked weekly), and what adding one nets you after fees.

A box alone is not a full set. Papers and warranty cards can't be legitimately replaced: never buy blank or replica papers.

## Vintage

Vintage models (Seiko 6309 Turtle, 6105 Willard, 6139 Pogue, 6138 Bullhead, vintage Omega Seamaster) are tagged **Vintage**. They need 1.5× the usual profit (`vintage_profit_x`) because condition and originality vary a lot. Each has a checklist: redialed dials, swapped movements (a Seiko that hacks or hand-winds has an NH35 inside), aftermarket bezels and hands, and serial numbers that must match the movement and production years (for Omega, check the Omega Vintage Database).

## Dashboard

Three tabs. **Deals**: every find (watches, collectibles, gold & silver) in one feed, best profit first, with category chips at the top. Each card shows price, profit and the most to pay, plus the one thing to check before buying; everything else is under Details. Set a status (Contacted, Bought, Sold, Passed) and filter by it. **Market**: what everything sells for and the most to pay. **Lookup**: identify a watch from photos. Light and dark mode follow your phone.

## Gold & silver (Deals → Metals)

Every scan the bot runs one eBay search from a rotating list (14k / 10k / 18k gold by the gram, gold scrap, sterling lots, 90% coin silver, fine silver...) and keeps only listings priced **under what the metal is worth by weight**. It reads the karat or silver purity and the weight from the title (grams, dwt, troy oz, "$10 face" for 90% coins), values it at today's spot price (gold-api.com) and counts profit as what a refiner or local gold buyer pays (85% of melt for gold, 80% for silver) minus the price, sales tax and $15 to ship or sell it. Deals need $40+ profit.

Skipped: plated, filled, "gold tone", vermeil, stainless, pearls, beads, watches, "untested", and titles with two different weights. Stones count 20% less metal. Anything under 35% of melt is shown as "too cheap" but never alerted (almost always plated or a wrong weight). The best new deals get their full listing read: if the item specifics say plated/brass the deal is dropped, a lower karat reprices it. Settings: `metals:` in config.yml.

## Wanted (Lookup → Wanted)

Add something a buyer is hunting for: what it is (brand + item), a top price, who it's for, must-haves and a photo.
Requests are saved in the encrypted notes. Each scan the bot searches the ones that waited longest (4 per scan) in
every eBay category, newest first, and keeps Buy It Now listings under the top price whose title names every word of
the request (box-only, parts, replicas and "inspired" items are skipped). Each find shows in Deals → Wanted and sends
a phone alert. A Lookup result has a "Watch for this" button that fills the request in. Settings: `wanted:` in config.yml.

## Collectibles: Pokemon cards (Deals → Collectibles)

Graded slabs and sealed product only. A list of in-demand cards (Moonbreon, the big Charizards, Prismatic Umbreon,
151 and Prismatic sealed...) lives in `bot/cards.py`; two are searched each scan, the longest-waiting first. Each
listing is grouped by exactly what it is (PSA 10, BGS 9.5, CGC Pristine 10, sealed, Pokemon Center sealed) and priced
against the median asking price of its own group (x 0.85), minus eBay's 13.25% trading-card fee, shipping, the price
and tax. Proxies, customs, fakes, non-English, lots, raw cards and opened / resealed / empty boxes are skipped; under
40% of market is shown but never alerted. The best new finds get their listing read (grade in item specifics, cert
number, "resealed" in the description). Settings: `settings.cards` in config.yml.

## Luxury: designer handbags & fine jewelry (Deals → Luxury)

Hermès (Birkin, Kelly, Constance), Chanel (Classic Flap, Boy), Louis Vuitton, Dior, Goyard, plus Cartier (Love, Juste un
Clou), Van Cleef Alhambra, Tiffany, Bulgari Serpenti and David Yurman. The list is in `bot/luxe.py`.

- Each piece is priced against the other listings of the same piece in the same condition (New / Pre-owned): it sells for
  about 85% of their median asking price. Profit takes off eBay's fee (15% up to $2,000, 9% above), insured shipping and
  your sales tax, and must be at least $150 and 10% of the price.
- Replicas, "inspired" pieces, dust bags, boxes, straps, inserts, charms and plated jewelry are skipped. Anything far
  below market is shown but never alerted. The best new finds get their description read for "not authentic", damage
  or missing pieces.
- Buy through eBay's Authenticity Guarantee (bags and jewelry over $500), or verify in person. Phone alerts only for
  pieces under your `alert_budget`.
