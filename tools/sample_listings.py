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
items = []
for m in models[:8]:
    ask = m["retail"] * random.uniform(1.0, 1.35)
    for i in range(12):
        items.append({"id": f"ebay:{m['id']}-{run}-{i}", "source": "ebay", "model": m["id"],
                      "title": f"{m['name']} {random.choice(['full set', 'watch only', '2023'])}",
                      "text": "", "price": round(ask * random.uniform(0.93, 1.08)), "url": "https://www.ebay.com/itm/1",
                      "image": "", "seller": f"seller{i}", "seller_score": random.randint(5, 3000),
                      "condition": "Pre-owned", "posted": now - i * 600})
if run >= 2:
    deals = [(models[0], 0.78, "Rolex Submariner Date 126610LN box and papers 2022", "reddit"),
             (models[3], 0.80, "Rolex Datejust 41 126300 blue jubilee watch only", "ebay"),
             (models[6], 0.74, "Omega Speedmaster Moonwatch 310.30.42.50.01.002 full set", "ebay")]
    for m, f, title, src in deals:
        base = m["retail"] * 1.17
        items.append({"id": f"{src}:deal-{m['id']}-{run}", "source": src, "model": m["id"], "title": title,
                      "text": title, "price": round(base * f), "url": "https://www.reddit.com/r/Watchexchange/",
                      "image": "", "seller": "u_dealer", "condition": "", "posted": now - 300})
json.dump(items, open(out, "w"), indent=1)
print(f"{len(items)} listings -> {out}")
