"""
Step 1: Pull Lux Wear's data from Shopify into CSV files (data/raw/).

What it pulls: products (with condition, brand, size and measurement fields),
orders and their items, and daily visitor / funnel stats from Shopify Analytics.
It does NOT pull customer names, phone numbers, emails or addresses.

Setup (once): copy .env.example to .env and fill in the three values.
Usage:
    python src/fetch_data.py
"""
import csv
import json
import os
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
API_VERSION = "2026-10"

PRODUCTS_QUERY = """
query($first:Int!,$after:String){ products(first:$first, after:$after, sortKey: CREATED_AT){
  pageInfo{hasNextPage endCursor}
  nodes{ id handle title status productType vendor tags createdAt publishedAt updatedAt
    totalInventory mediaCount{count} seo{title description} collections(first:10){nodes{title}}
    variants(first:1){nodes{price compareAtPrice selectedOptions{name value}
      inventoryItem{unitCost{amount}}}}
    metafields(first:30, namespace:"custom"){nodes{key value}} } } }"""

ORDERS_QUERY = """
query($first:Int!,$after:String){ orders(first:$first, after:$after, sortKey: CREATED_AT){
  pageInfo{hasNextPage endCursor}
  nodes{ id name createdAt cancelledAt cancelReason displayFinancialStatus displayFulfillmentStatus
    paymentGatewayNames subtotalPriceSet{shopMoney{amount}} totalShippingPriceSet{shopMoney{amount}}
    totalPriceSet{shopMoney{amount}} totalDiscountsSet{shopMoney{amount}}
    lineItems(first:50){nodes{ product{id} title quantity originalUnitPriceSet{shopMoney{amount}} }} } } }"""

SESSIONS_QL = ("FROM sessions SHOW sessions, sessions_with_cart_additions, "
               "sessions_that_reached_checkout, sessions_that_completed_checkout "
               "WHERE human_or_bot_session = 'human' TIMESERIES day SINCE -365d UNTIL today")
TRAFFIC_QL = ("FROM sessions SHOW sessions GROUP BY referrer_source, session_device_type "
              "WHERE human_or_bot_session = 'human' SINCE -365d UNTIL today "
              "ORDER BY sessions DESC LIMIT 100")

MEASURE_KEYS = ["brand", "model", "condition", "tagged_size", "size_eu", "size_uk", "size_us",
                "chest", "length", "sleeve", "waist", "jacket_type", "material", "condition_notes"]


# --------------------------------------------------------------------------- auth
def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    need = ["SHOPIFY_SHOP", "SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing {', '.join(missing)}. Copy .env.example to .env and fill it in.")
    shop = os.environ["SHOPIFY_SHOP"].replace(".myshopify.com", "").strip()
    return shop, os.environ["SHOPIFY_CLIENT_ID"], os.environ["SHOPIFY_CLIENT_SECRET"]


def get_token(shop, client_id, secret):
    """Client credentials grant: swaps the app's ID + secret for a 24-hour access token."""
    r = requests.post(f"https://{shop}.myshopify.com/admin/oauth/access_token",
                      data={"grant_type": "client_credentials", "client_id": client_id,
                            "client_secret": secret}, timeout=30)
    if r.status_code != 200:
        sys.exit(f"Could not get an access token ({r.status_code}): {r.text[:300]}")
    return r.json()["access_token"]


class Shopify:
    def __init__(self):
        self.shop, cid, secret = load_env()
        self.url = f"https://{self.shop}.myshopify.com/admin/api/{API_VERSION}/graphql.json"
        self.headers = {"X-Shopify-Access-Token": get_token(self.shop, cid, secret),
                        "Content-Type": "application/json"}

    def query(self, q, variables=None):
        r = requests.post(self.url, headers=self.headers, timeout=60,
                          json={"query": q, "variables": variables or {}})
        r.raise_for_status()
        body = r.json()
        if body.get("errors"):
            sys.exit(f"Shopify returned errors: {json.dumps(body['errors'])[:500]}")
        return body["data"]

    def all_nodes(self, q, field):
        nodes, after = [], None
        while True:
            page = self.query(q, {"first": 100, "after": after})[field]
            nodes += page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                return nodes
            after = page["pageInfo"]["endCursor"]

    def shopifyql(self, ql):
        q = 'query { r: shopifyqlQuery(query: %s) { parseErrors tableData { columns { name } rows } } }'
        res = self.query(q % json.dumps(ql))["r"]
        if res["parseErrors"]:
            sys.exit(f"ShopifyQL error: {res['parseErrors']}")
        return res["tableData"]["rows"]


# --------------------------------------------------------------------------- parsing
def _num_id(gid):
    return gid.rsplit("/", 1)[-1] if gid else ""


def _money(obj):
    try:
        return float(obj["shopMoney"]["amount"])
    except (TypeError, KeyError):
        return None


def parse_products(nodes):
    rows = []
    for p in nodes:
        v = (p["variants"]["nodes"] or [{}])[0]
        mf = {m["key"]: m["value"] for m in p["metafields"]["nodes"]}
        cost = ((v.get("inventoryItem") or {}).get("unitCost") or {}).get("amount")
        desc = p.get("seo") or {}
        row = {
            "product_id": _num_id(p["id"]), "handle": p["handle"], "title": p["title"],
            "status": p["status"], "product_type": p["productType"], "vendor": p["vendor"],
            "tags": "|".join(p["tags"]), "created_at": p["createdAt"],
            "published_at": p["publishedAt"], "updated_at": p["updatedAt"],
            "total_inventory": p["totalInventory"], "image_count": p["mediaCount"]["count"],
            "price": v.get("price"), "compare_at_price": v.get("compareAtPrice"),
            "unit_cost": cost,
            "variant_option": " / ".join(o["value"] for o in v.get("selectedOptions", [])),
            "collections": "|".join(c["title"] for c in p["collections"]["nodes"]),
            "seo_title": desc.get("title") or "", "seo_description": desc.get("description") or "",
        }
        for k in MEASURE_KEYS:
            row[k] = re.sub(r"\s+", " ", mf.get(k, "") or "").strip()
        rows.append(row)
    return rows


def parse_orders(nodes):
    orders, lines = [], []
    for o in nodes:
        oid = _num_id(o["id"])
        items = o["lineItems"]["nodes"]
        orders.append({
            "order_id": oid, "order_name": o["name"], "created_at": o["createdAt"],
            "cancelled_at": o["cancelledAt"] or "", "cancel_reason": o["cancelReason"] or "",
            "financial_status": o["displayFinancialStatus"],
            "fulfillment_status": o["displayFulfillmentStatus"],
            "gateway": "|".join(o["paymentGatewayNames"]),
            "subtotal": _money(o["subtotalPriceSet"]), "shipping": _money(o["totalShippingPriceSet"]),
            "total": _money(o["totalPriceSet"]), "discounts": _money(o["totalDiscountsSet"]),
            "item_count": sum(i["quantity"] for i in items),
        })
        for i in items:
            lines.append({"order_id": oid, "product_id": _num_id((i["product"] or {}).get("id")),
                          "title": i["title"], "quantity": i["quantity"],
                          "unit_price": _money(i["originalUnitPriceSet"])})
    return orders, lines


def write_csv(path, rows, columns=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = columns or (list(rows[0].keys()) if rows else [])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)
    print(f"  {path.name:<22} {len(rows):>5} rows")


ORDER_COLS = ["order_id", "order_name", "created_at", "cancelled_at", "cancel_reason",
              "financial_status", "fulfillment_status", "gateway", "subtotal", "shipping",
              "total", "discounts", "item_count"]
LINE_COLS = ["order_id", "product_id", "title", "quantity", "unit_price"]
SESSION_COLS = ["day", "sessions", "sessions_with_cart_additions",
                "sessions_that_reached_checkout", "sessions_that_completed_checkout"]
TRAFFIC_COLS = ["referrer_source", "session_device_type", "sessions"]


def main():
    s = Shopify()
    print(f"Connected to {s.shop}.myshopify.com. Downloading...")
    write_csv(RAW / "products.csv", parse_products(s.all_nodes(PRODUCTS_QUERY, "products")))
    orders, lines = parse_orders(s.all_nodes(ORDERS_QUERY, "orders"))
    write_csv(RAW / "orders.csv", orders, ORDER_COLS)
    write_csv(RAW / "order_lines.csv", lines, LINE_COLS)
    write_csv(RAW / "sessions_daily.csv", s.shopifyql(SESSIONS_QL), SESSION_COLS)
    write_csv(RAW / "traffic_sources.csv", s.shopifyql(TRAFFIC_QL), TRAFFIC_COLS)
    print("Done. Now run: python src/luxlens.py")


if __name__ == "__main__":
    main()
