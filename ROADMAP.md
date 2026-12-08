# Roadmap

Where this is going: from a deal-finding bot to a flipping business (watches first: your own store, sourcing for paying clients), and then **LowBuy**, a flipping app other people pay for.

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
  - factory and stock photos;
  - "how to spot a real one" checklists.
- Watch-only detection: priced against other watch-only listings, with the full-set premium and the original box cost.
- Vintage category (5 models) with originality checklists and a 1.5× profit bar.
- Japan sourcing: Buyee / ZenMarket / Yahoo / Mercari links, Yahoo sold prices, a yen calculator and "buy under ¥".
- Gold & silver: eBay listings priced under melt value, with spot price, profit and max pay.
- Collectibles: Pokémon cards, graded slabs (grade 8+) and sealed product under market.
- Lookup: identify a watch from up to 4 photos or keywords and find it cheaper; compare it to the stock photo with a checklist; price a Facebook lot watch by watch (one photo each). All free.
- Dashboard (LowBuy): 3 tabs. Deals is one feed for every category; Market shows what everything sells for and the most to pay; Lookup identifies a watch. Dark mode, works as a phone app, statuses and notes sync between devices, updates itself.

## Phase 1: Prove it ← now
- [ ] First 3 real flips, including one Japan buy
- [ ] Record each flip's real profit (paid, fees, shipping, sold for). The Flips tab was removed on 2026-12-08, so keep these somewhere: the screenshots are LowBuy's marketing later
- [x] Gold & silver under melt value: quick small flips to a refiner or local buyer
- [x] Pokémon cards added (under Collectibles); cracked phones tried and retired 2026-12-08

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

## Phase 6: LowBuy, the app
**Slogan: "Investing in physical items can seem daunting. Now it's easy. With LowBuy, everyone gets a slice of the pie."**

A flipping app for everyone: the first to know about a deal gets it. If you're not in, you miss out.

**Free:** the page shows 5 leads, nothing more. **Pro, $6/month (USD):** the full feed, every alert instantly.

- [ ] More categories through eBay: sneakers, clothing, more collectibles
- [ ] Accounts and logins (free vs subscriber)
- [ ] Free page: 5 leads only; subscribe to see the rest
- [ ] Payments (Stripe on the web; Apple / Google take 15–30% inside their stores)
- [ ] A real server instead of free GitHub: only sends free users their 5 leads, more eBay searches, private data
- [ ] eBay developer approval for a commercial app and higher search limits
- [ ] Personal filters (budget, categories) so members aren't all chasing the same deal
- [ ] eBay Partner Network links on "Open on eBay" (commission on purchases; can start any time)
- [ ] Start small: 20–50 paying members before the app stores
- [ ] Marketing: real flips with real numbers. Never promise income.

**Goal:** members who make more from the alerts than they pay, and keep paying.

## Phase 7: Sponsored spots and a marketplace
Once LowBuy has real traffic, in this order (each step pays for the next):

1. **Sponsored spots:** sellers pay to show near the top.
   - [ ] Always labeled "Sponsored" (US ad rules require it)
   - [ ] Paid spots never change a deal's score or "pay up to": members pay for honest deals
2. **Consignment:** sell other people's items for a cut, through the store from Phase 4.
3. **Full marketplace:** anyone lists, LowBuy takes a cut of each sale.
   - [ ] Payments and seller payouts (Stripe Connect or similar, never handle card details yourself)
   - [ ] Buyer protection, returns and disputes
   - [ ] Authenticity checks (watches, sneakers, cards) and fraud checks
   - [ ] Sales tax collected for sellers (marketplace facilitator laws in most US states)
   - [ ] Check eBay's developer terms first: deals found through eBay's data usually have to send buyers to eBay

**Goal:** LowBuy earns from sellers as well as members.

## Parked
- Pre-selling watches you don't own yet on Marketplace: no. Sourcing (Phase 2) is the honest version.

The numbers in the goals are targets, not promises. Your recorded flips will show what's realistic.
