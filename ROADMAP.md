# Roadmap

Where this is going: from a deal-finding bot to a watch business that finds watches for you, sells them on your own store, and sources for paying clients.

Each phase has a goal to hit before moving on. Each goal is what makes the next phase safe.

## Where we are (December 2026)

**Built and running (every 10 minutes, on GitHub, with nothing needed from your computer)**
- eBay deal finder: 54 models, US and international, Buy It Now and ending auctions. It sends phone alerts through ntfy.
- Pricing:
  - "sells for" from probable sales, US prices first, capped at 90% of retail;
  - eBay fees, sales tax and import duty all counted.
- Demand score for each model (hot / steady / slow): only fast sellers alert, and slow ones need 2× profit.
- Originality checks:
  - listing text vs factory specs;
  - AI photo check, when an Anthropic key is set;
  - factory and stock photos;
  - "how to spot a real one" checklists.
- Watch-only detection: priced against other watch-only listings, with the full-set premium and the original box cost.
- Vintage category (5 models) with originality checklists and a 1.5× profit bar.
- Japan sourcing: Buyee / ZenMarket / Yahoo / Mercari links, Yahoo sold prices, a yen calculator and "buy under ¥".
- Gold & silver: eBay listings priced under melt value, with spot price, profit and max pay.
- Lookup: identify a watch from up to 4 photos or keywords and find it cheaper; ask a question about your photos ("is it real?"); or go through a Facebook lot watch by watch. The AI parts need the `ANTHROPIC_API_KEY` secret.
- Dashboard: iOS style, works as a phone app, statuses and notes sync between devices, updates itself.

## Phase 1: Prove it ← now
- [ ] First 3 real flips, including one Japan buy
- [x] Profit tracker (Flips tab): what you paid, actual fees and shipping, what it sold for, days to sell
- [x] Your real sale prices count in the bot's market prices
- [x] Gold & silver under melt value (Metals tab): quick small flips to a refiner or local buyer

**Goal:** 10 flips done, real average profit per flip known.

## Phase 2: Sourcing for clients (your focus)
- [ ] Make sure the `PASSPHRASE` secret is set first: client names and contacts must be encrypted, because the repo is public
- [ ] Client requests on the dashboard: who it's for, what they want, their top price, must have box/papers
- [ ] The bot searches every open request and works out your cost + your fee + shipping to them
- [ ] Phone alert when a watch fits a client's budget
- [ ] "Copy quote" message to send the client (no listing link, so they can't go around you)
- [ ] Japan "buy under ¥" for each request
- [ ] Later: a public request form so clients submit on their own

**Goal:** a few paying clients, fee income with no money tied up in stock. Use a written agreement for each deal.

## Phase 3: Scale the flips
- [ ] eBay listing writer: title, description and price drafted from what the bot already knows
- [ ] Raise the budget toward Omega / Tudor / Grand Seiko once the tracker proves the numbers

**Goal:** 4–8 flips a month, with money coming back fast.

## Phase 4: Your own store
- [ ] A simple site: watches you own, your photos, factory specs, originality checklist for each
- [ ] Checkout through Shopify or Stripe (never handle card details yourself)
- [ ] Resale certificate, sales tax, returns policy

**Goal:** repeat buyers and no eBay fee (~13%).

## Phase 5: Buyers on autopilot
- [ ] Buyer list: people sign up for "tell me when you get a ___"
- [ ] Matching deals or new stock text/email them automatically

**Goal:** sell before listing.

## Parked
- Consignment (selling other people's watches for a cut): after the store exists.
- Pre-selling watches you don't own yet on Marketplace: no. Sourcing (Phase 2) is the honest version.

The numbers in the goals are targets, not promises. The profit tracker will show what's realistic.
