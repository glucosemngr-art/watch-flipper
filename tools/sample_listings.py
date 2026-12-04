"""Make fake listings for testing: python tools/sample_listings.py OUT.json RUN_NUMBER
Run 1 = market history only. Run 2 = adds a few under-priced listings that should become leads."""
import json
import random
import sys
import time

import yaml

out, run = sys.argv[1], int(sys.argv[2])
random.seed(run)
models = yaml.safe_load(open("config.yml", encoding="utf-8"))["models"]
now = int(time.time())
DAY_S = 86400
items = []
for m in models[:8]:
    ask = (m.get("retail") or 700) * random.uniform(1.0, 1.35)
    for i in range(12):
        items.append({"id": f"ebay:{m['id']}-{run}-{i}", "source": "ebay", "model": m["id"],
                      "title": f"{m['name']} {random.choice(['full set', 'watch only', '2023'])}",
                      "text": "", "price": round(ask * random.uniform(0.93, 1.08)), "url": "https://www.ebay.com/itm/1",
                      "image": "", "seller": f"seller{i}", "seller_score": random.randint(5, 3000),
                      "condition": "Pre-owned", "posted": now - i * 600})
if run >= 2:
    deals = [(models[0], 0.62, "Seiko SPB143 box and papers 2022"),
             (models[3], 0.80, "Seiko SARB033 watch only"),
             (models[7], 0.58, "Tissot PRX Powermatic 80 full set")]
    for m, f, title in deals:
        base = (m.get("retail") or 700) * 1.17
        items.append({"id": f"ebay:deal-{m['id']}-{run}", "source": "ebay", "model": m["id"], "title": title,
                      "text": title, "price": round(base * f), "url": "https://www.ebay.com/itm/1",
                      "image": "", "seller": "dealer", "condition": "", "posted": now - 300})
    # auctions ending in 20 minutes: one still cheap (should alert), one already bid up (should not)
    for m, f, n in [(models[1], 0.45, 3), (models[2], 1.1, 14)]:
        base = (m.get("retail") or 700) * 1.17
        items.append({"id": f"ebay-auction:{m['id']}-{run}", "source": "ebay", "auction": True, "model": m["id"],
                      "title": f"{m['name']} no reserve", "text": "", "price": round(base * f) + 20, "shipping": 20,
                      "bids": n, "ends": now + 20 * 60, "url": "https://www.ebay.com/itm/2", "image": "",
                      "seller": "estate_sales", "condition": "Pre-owned", "posted": now - 6 * DAY_S})
json.dump(items, open(out, "w"), indent=1)
print(f"{len(items)} listings -> {out}")
