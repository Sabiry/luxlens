"""
Makes a DEMO dataset in exactly the format fetch_data.py writes, so anyone can
run LuxLens (and see the sales modules switched on) without access to the store.
It simulates ~4 months of a thrift shop like Lux Wear. All numbers are made up.

Usage:
    python src/make_demo_data.py                  # writes data/demo/
    python src/luxlens.py --data data/demo --out outputs_demo --label "DEMO DATA" --launch-date none
"""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from fetch_data import LINE_COLS, ORDER_COLS, SESSION_COLS, TRAFFIC_COLS

OUT = Path(__file__).resolve().parents[1] / "data" / "demo"
rng = np.random.default_rng(21)
DAYS = 120
END = datetime.now(timezone.utc).replace(microsecond=0)
START = END - timedelta(days=DAYS)

# type, category, price range, cost share, base daily chance of selling
TYPES = [("Jacket", "Jackets", (4500, 11000), .58, .050), ("Hoodie", "Tops", (2800, 5500), .45, .040),
         ("Training Top", "Tops", (2800, 4500), .45, .030), ("Sweatshirt", "Tops", (2800, 4500), .45, .032),
         ("Joggers", "Bottoms", (2500, 6000), .40, .030), ("Shorts", "Bottoms", (2500, 5000), .40, .022),
         ("Shoes", "Shoes", (6000, 10500), .62, .036), ("Backpack", "Others", (3000, 7000), .50, .018)]
TYPE_P = [.26, .12, .08, .06, .12, .08, .22, .06]
BRANDS = {"The North Face": 1.5, "Nike": 1.3, "Adidas": 1.1, "Salomon": 1.4, "Columbia": 1.0,
          "Uniqlo": 1.2, "Puma": 0.8, "Decathlon": 0.7, "Under Armour": 0.9, "Merrell": 1.0}
SIZE_EFFECT = {"S": .7, "M": 1.2, "L": 1.25, "XL": .9, "XS": .5}


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def write(name, rows, cols):
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"  {name:<22} {len(rows):>5} rows")


def main():
    products, orders, lines = [], [], []
    n_items = 230
    order_no = 1001
    for i in range(n_items):
        t = rng.choice(len(TYPES), p=TYPE_P)
        ptype, cat, (lo, hi), cost_share, base = TYPES[t]
        brand = rng.choice(list(BRANDS))
        gender = "women" if rng.random() < .28 else "men"
        size = (f"EU {rng.choice([40, 41, 42, 43, 44, 45])}" if cat == "Shoes"
                else rng.choice(list(SIZE_EFFECT), p=[.18, .32, .30, .14, .06]))
        price = round(rng.uniform(lo, hi), -2) - 1
        cost = round(price * cost_share * rng.uniform(.8, 1.2), -2)
        listed = START + timedelta(days=float(DAYS * rng.beta(1.1, 1.3)), hours=float(rng.uniform(9, 22)))
        # chance of selling each day: brand, size, price, department and winter demand for jackets
        rate = base * BRANDS[brand] * SIZE_EFFECT.get(size, 1.0) * (lo / price) ** .9
        rate *= 1.25 if gender == "men" else .9
        days_to_sell = rng.exponential(1 / rate)
        sold_at = listed + timedelta(days=float(days_to_sell))
        is_sold = sold_at < END
        pid = str(9000000000000 + i)
        handle = f"demo-{ptype.lower().replace(' ', '-')}-{i}"
        coll = {"Jackets": "Jackets", "Tops": "Tops" if rng.random() < .5 else "",
                "Bottoms": "Trousers" if ptype == "Joggers" else "", "Shoes": "Shoes",
                "Others": "Outdoor Gear"}[cat]
        products.append({
            "product_id": pid, "handle": handle,
            "title": f"{brand} {ptype} – {rng.choice(['Black', 'Navy', 'Grey', 'Olive'])} – {size}",
            "status": "ARCHIVED" if is_sold else "ACTIVE", "product_type": ptype, "vendor": "Lux Wear",
            "tags": "|".join([gender, cat.lower(), "condition-premium-plus"]),
            "created_at": iso(listed - timedelta(hours=2)), "published_at": iso(listed),
            "updated_at": iso(min(sold_at, END)), "total_inventory": 0 if is_sold else 1,
            "image_count": int(rng.choice([3, 4, 5, 6], p=[.08, .5, .3, .12])),
            "price": f"{price:.2f}", "compare_at_price": "",
            "unit_cost": f"{cost:.2f}" if rng.random() < .85 else "",
            "variant_option": size, "collections": "|".join(
                x for x in ["Men" if gender == "men" else "Women", coll, "New Arrivals"] if x),
            "seo_title": f"{brand} {ptype}", "seo_description": f"Pre-loved {brand} {ptype}",
            "brand": brand, "model": ptype, "condition": rng.choice(["Premium+", "Premium"], p=[.7, .3]),
            "tagged_size": "" if cat == "Shoes" else size,
            "size_eu": size.replace("EU ", "") if cat == "Shoes" else "", "size_uk": "", "size_us": "",
            "chest": "" if cat not in ("Jackets", "Tops") or rng.random() < .06 else f"{rng.integers(20, 26)}\"",
            "length": f"{rng.integers(17, 40)}\"" if cat != "Shoes" else "",
            "sleeve": f"{rng.integers(23, 29)}\"" if cat in ("Jackets", "Tops") else "",
            "waist": f"{rng.integers(28, 36)}\"" if cat == "Bottoms" else "",
            "jacket_type": "", "material": "", "condition_notes": "",
        })
        # a few orders get cancelled (unpaid manual payments); the item then stays for sale
        if is_sold or rng.random() < .03:
            cancelled = rng.random() < .1 or not is_sold
            when = sold_at if is_sold else listed + timedelta(days=float(rng.uniform(1, 10)))
            if when >= END:
                continue
            oid = str(7000000000000 + order_no)
            ship = 400 if price > 4500 else 300
            orders.append({
                "order_id": oid, "order_name": f"#{order_no}", "created_at": iso(when),
                "cancelled_at": iso(when + timedelta(hours=25)) if cancelled else "",
                "cancel_reason": "OTHER" if cancelled else "",
                "financial_status": "VOIDED" if cancelled else "PAID",
                "fulfillment_status": "UNFULFILLED" if cancelled else "FULFILLED",
                "gateway": rng.choice(["Easypaisa", "JazzCash", "Bank Deposit"], p=[.45, .35, .2]),
                "subtotal": price, "shipping": ship, "total": price + ship, "discounts": 0, "item_count": 1})
            lines.append({"order_id": oid, "product_id": pid, "title": products[-1]["title"],
                          "quantity": 1, "unit_price": price})
            order_no += 1
            if cancelled and is_sold:     # re-sold later to another buyer
                oid2 = str(7000000000000 + order_no)
                orders.append({**orders[-1], "order_id": oid2, "order_name": f"#{order_no}",
                               "created_at": iso(when + timedelta(hours=30)), "cancelled_at": "",
                               "cancel_reason": "", "financial_status": "PAID",
                               "fulfillment_status": "FULFILLED"})
                lines.append({**lines[-1], "order_id": oid2})
                order_no += 1
    # one order still waiting for payment, past the deadline
    live = [p for p in products if p["status"] == "ACTIVE"]
    if live:
        p = live[0]
        oid = str(7000000000000 + order_no)
        orders.append({"order_id": oid, "order_name": f"#{order_no}", "created_at": iso(END - timedelta(hours=30)),
                       "cancelled_at": "", "cancel_reason": "", "financial_status": "PENDING",
                       "fulfillment_status": "UNFULFILLED", "gateway": "Bank Deposit",
                       "subtotal": p["price"], "shipping": 400, "total": float(p["price"]) + 400,
                       "discounts": 0, "item_count": 1})
        lines.append({"order_id": oid, "product_id": p["product_id"], "title": p["title"],
                      "quantity": 1, "unit_price": p["price"]})

    sessions = []
    for d in range(DAYS + 1):
        day = (START + timedelta(days=d)).date()
        visits = int(rng.poisson(15 + 45 * d / DAYS))
        cart = int(rng.binomial(visits, .11))
        checkout = int(rng.binomial(cart, .75))
        done = sum(1 for o in orders if o["created_at"][:10] == day.isoformat())
        sessions.append({"day": day.isoformat(), "sessions": visits, "sessions_with_cart_additions": cart,
                         "sessions_that_reached_checkout": max(checkout, done),
                         "sessions_that_completed_checkout": done})
    traffic = [{"referrer_source": s, "session_device_type": d, "sessions": n}
               for s, d, n in [("direct", "mobile", 2100), ("social", "mobile", 1500),
                               ("search", "mobile", 900), ("direct", "desktop", 600),
                               ("search", "desktop", 300), ("social", "desktop", 120)]]

    write("products.csv", products, list(products[0].keys()))
    write("orders.csv", orders, ORDER_COLS)
    write("order_lines.csv", lines, LINE_COLS)
    write("sessions_daily.csv", sessions, SESSION_COLS)
    write("traffic_sources.csv", traffic, TRAFFIC_COLS)
    print(f"Demo data written to {OUT}")


if __name__ == "__main__":
    main()
