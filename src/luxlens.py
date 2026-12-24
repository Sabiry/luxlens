"""
Step 2: LuxLens, the resale decision engine for Lux Wear.

Reads the CSVs from fetch_data.py (or the demo data), builds a SQLite model and
runs six modules. Modules that need sales history switch on by themselves once
enough items have sold.

  1. Catalogue snapshot       what is in stock, at what prices and margins
  2. Listing quality audit    which listings are missing details shoppers need
  3. Visitors and checkout    traffic, funnel, unpaid manual-payment orders
  4. Stock aging & markdowns  what is getting old, and what to discount
  5. Time to sell             how fast each kind of item sells     (needs sales)
  6. Sourcing guide           what to buy more / less of, and why  (needs sales)

Usage:
    python src/luxlens.py                                   # live store data
    python src/luxlens.py --data data/demo --out outputs_demo --label "DEMO DATA" --launch-date none
"""
import argparse
import base64
import html
import io
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
import matplotlib.dates
import matplotlib.ticker
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import config as C

ROOT = Path(__file__).resolve().parents[1]
CATS = ["Jackets", "Tops", "Bottoms", "Shoes", "Others"]

# chart style
BLUE, ORANGE, AQUA, PURPLE, GREY = "#257de0", "#f47230", "#00b894", "#8a5cf6", "#b8b8b8"
CAT_COLORS = dict(zip(CATS + ["Unmapped"], [BLUE, ORANGE, AQUA, PURPLE, "#e0a100", GREY]))
INK, INK_2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK_2,
    "xtick.color": INK_2, "ytick.color": INK_2, "axes.titlecolor": INK,
    "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "figure.dpi": 110, "savefig.bbox": "tight",
})


def rs(x):
    return f"{C.CURRENCY} {x:,.0f}" if pd.notna(x) else "n/a"


# =========================================================================== data
def build_db(data_dir: Path, db: Path, as_of: str) -> sqlite3.Connection:
    files = ["products", "orders", "order_lines", "sessions_daily", "traffic_sources"]
    missing = [f for f in files if not (data_dir / f"{f}.csv").exists()]
    if missing:
        raise SystemExit(f"Missing in {data_dir}: {', '.join(missing)}. Run src/fetch_data.py first.")
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    for f in files:
        dtype = str if f == "products" else {"product_id": str, "order_id": str}
        df = pd.read_csv(data_dir / f"{f}.csv", dtype=dtype, keep_default_na=False, na_values=[""])
        if f == "products":
            for c in df.columns:
                if df[c].dtype == object:
                    df[c] = df[c].fillna("")
        df.to_sql(f, con, index=False)
    pd.DataFrame(list(C.CATEGORY_MAP.items()), columns=["type_key", "category"]).to_sql(
        "category_map", con, index=False)
    pd.DataFrame(C.PRICE_BANDS, columns=["low", "high", "band"]).to_sql("price_bands", con, index=False)
    pd.DataFrame({"run_at": [as_of]}).to_sql("run_info", con, index=False)
    con.executescript((ROOT / "sql" / "01_model.sql").read_text())
    return con


# =========================================================================== helpers
def fig_to_b64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def save_and_embed(fig, out_dir: Path, name: str):
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_dir / f"{name}.png")
    return fig_to_b64(fig)


def kaplan_meier(days, sold):
    """Share of items still unsold after t days, counting unsold items as
    'still waiting' (censored) instead of ignoring them."""
    d = np.asarray(days, float); e = np.asarray(sold, int)
    times = np.unique(d[e == 1])
    surv, s = [], 1.0
    for t in times:
        at_risk = (d >= t).sum()
        events = ((d == t) & (e == 1)).sum()
        s *= 1 - events / at_risk if at_risk else 1
        surv.append(s)
    return pd.DataFrame({"t": times, "unsold": surv})


def km_at(km, t):
    k = km[km.t <= t]
    return float(k.unsold.iloc[-1]) if len(k) else 1.0


def km_median(km):
    k = km[km.unsold <= 0.5]
    return float(k.t.iloc[0]) if len(k) else np.nan


def table_html(df, max_rows=25, escape=True):
    return df.head(max_rows).to_html(index=False, border=0, classes="t", na_rep="–",
                                     escape=escape, float_format=lambda x: f"{x:,.0f}")


class Section:
    def __init__(self, num, title, status="active", note=""):
        self.num, self.title, self.status, self.note = num, title, status, note
        self.bullets, self.blocks = [], []

    def bullet(self, text):
        self.bullets.append(text)

    def chart(self, b64):
        self.blocks.append(f'<img src="data:image/png;base64,{b64}">')

    def table(self, title, df, max_rows=25, escape=True):
        more = f" (first {max_rows} of {len(df)})" if len(df) > max_rows else ""
        self.blocks.append(f"<h4>{html.escape(title)}{more}</h4>{table_html(df, max_rows, escape)}")


# =========================================================================== modules
def m1_catalogue(con, charts):
    s = Section(1, "Catalogue snapshot")
    live = pd.read_sql("SELECT * FROM live_stock", con)
    if live.empty:
        s.bullet("No live stock found.")
        return s, {}
    has_cost = live.unit_cost.notna()
    margin = (live.price - live.unit_cost)[has_cost]
    m = {"live_items": len(live), "stock_value": live.price.sum(),
         "stock_cost": live.unit_cost.sum(), "avg_price": live.price.mean(),
         "avg_margin_pct": 100 * margin.sum() / live.price[has_cost].sum() if has_cost.any() else np.nan}
    s.bullet(f"**{m['live_items']} items** for sale, worth **{rs(m['stock_value'])}** at list price "
             f"(average {rs(m['avg_price'])}).")
    if has_cost.any():
        s.bullet(f"Cost is recorded for {has_cost.sum()} of {len(live)} items. Their expected gross "
                 f"margin is **{m['avg_margin_pct']:.0f}%** of the selling price "
                 f"({rs(margin.sum())} profit if all sell at list price).")
    g = live.gender.value_counts()
    s.bullet("By department: " + ", ".join(f"{k} {v}" for k, v in g.items()) + ".")
    for dept in ["Men", "Women"]:
        if g.get(dept, 0) == 0:
            s.bullet(f"**Gap:** no {dept}'s items are live, though the site has a {dept} section.")
    top_brands = live.brand.value_counts().head(5)
    s.bullet("Top brands: " + ", ".join(f"{b} ({n})" for b, n in top_brands.items()) + ".")

    by_cat = (live.groupby("category").agg(items=("product_id", "count"),
                                           avg_price=("price", "mean"),
                                           min_price=("price", "min"), max_price=("price", "max"),
                                           stock_value=("price", "sum"))
              .reindex([c for c in CATS + ["Unmapped"] if c in set(live.category)]).reset_index())
    cost_cat = live[has_cost].groupby("category").apply(
        lambda x: 100 * (x.price - x.unit_cost).sum() / x.price.sum(), include_groups=False)
    by_cat["margin_pct"] = by_cat.category.map(cost_cat)

    fig, axes = plt.subplots(1, 2, figsize=(11, 3.6))
    ax = axes[0]
    bars = ax.bar(by_cat.category, by_cat["items"],
                  color=[CAT_COLORS[c] for c in by_cat.category], width=0.6)
    for b in bars:
        ax.annotate(f"{int(b.get_height())}", (b.get_x() + b.get_width() / 2, b.get_height()),
                    ha="center", va="bottom", fontsize=9, color=INK, xytext=(0, 2),
                    textcoords="offset points")
    ax.set_title("Live items by category"); ax.grid(axis="x", visible=False)
    ax = axes[1]
    for i, c in enumerate(by_cat.category):
        y = live[live.category == c].price
        ax.scatter(np.full(len(y), i) + np.random.default_rng(i).uniform(-.15, .15, len(y)), y,
                   s=34, color=CAT_COLORS[c], alpha=.8, edgecolor="white", linewidth=1)
    ax.set_xticks(range(len(by_cat)), by_cat.category)
    ax.set_title(f"Price of each item ({C.CURRENCY})"); ax.grid(axis="x", visible=False)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    s.chart(save_and_embed(fig, charts, "01_catalogue"))

    by_cat = by_cat.rename(columns={"category": "Category", "items": "Items",
                                    "avg_price": "Avg price", "min_price": "Min", "max_price": "Max",
                                    "stock_value": "Stock value", "margin_pct": "Margin %"})
    s.table("By category", by_cat)
    sizes = (live.groupby(["category", "size"]).size().rename("n").reset_index()
             .sort_values(["category", "n"], ascending=[True, False]))
    sizes = (sizes.groupby("category", sort=False)
             .apply(lambda g: ", ".join(f"{z} ({n})" for z, n in zip(g["size"], g.n)), include_groups=False)
             .rename("Sizes in stock (count)").reset_index().rename(columns={"category": "Category"}))
    s.table("Size mix", sizes)
    return s, m


def m2_quality(con, charts, out_tables):
    s = Section(2, "Listing quality audit")
    live = pd.read_sql("SELECT * FROM live_stock", con)
    if live.empty:
        return s, {}
    checks = {}
    checks["Category recognised"] = live.category != "Unmapped"

    def in_cat_collection(r):
        words = C.CATEGORY_COLLECTION_WORDS.get(r.category, [])
        return any(w.lower() in (r.collections or "").lower() for w in words)
    checks["In its category collection"] = live.apply(in_cat_collection, axis=1)
    checks["Condition grade"] = live.condition != "Missing"
    checks["Brand"] = live.brand != "Unknown"
    checks["Size"] = live["size"] != "Missing"

    def measured(r):
        need = C.REQUIRED_MEASUREMENTS.get(r.category, [])
        return all(str(r.get(k, "") or "").strip() not in ("", "nan") for k in need)
    checks["Measurements"] = live.apply(measured, axis=1)
    checks[f"{C.MIN_IMAGES}+ photos"] = live.image_count >= C.MIN_IMAGES
    checks["SEO title & description"] = (live.seo_title.fillna("").str.len() > 0) & \
                                        (live.seo_description.fillna("").str.len() > 0)
    checks["Cost recorded"] = live.unit_cost.notna()

    pct = pd.Series({k: 100 * v.mean() for k, v in checks.items()}).sort_values()
    fig, ax = plt.subplots(figsize=(8, 0.42 * len(pct) + 1.2))
    colors = [ORANGE if v < 90 else BLUE for v in pct]
    bars = ax.barh(pct.index, pct.values, color=colors, height=0.6)
    for b, v in zip(bars, pct.values):
        ax.annotate(f"{v:.0f}%", (b.get_width(), b.get_y() + b.get_height() / 2), xytext=(4, 0),
                    textcoords="offset points", va="center", fontsize=9, color=INK)
    ax.set_xlim(0, 112); ax.set_title("Share of live listings passing each check")
    ax.grid(axis="y", visible=False)
    s.chart(save_and_embed(fig, charts, "02_listing_quality"))

    issues = []
    for k, ok in checks.items():
        for _, r in live[~ok].iterrows():
            issues.append({"Item": r.title, "Category": r.category, "Problem": k,
                           "Link": f"{C.STORE_URL}/products/{r.handle}"})
    issues = pd.DataFrame(issues)
    n_bad = issues.Item.nunique() if len(issues) else 0
    s.bullet(f"**{len(live) - n_bad} of {len(live)}** live listings pass every check.")
    for k, v in pct.items():
        if v < 100:
            s.bullet(f"{k}: {(~checks[k]).sum()} listing(s) fail ({v:.0f}% pass).")
    if (live.category == "Unmapped").any():
        s.bullet("Unrecognised product types: " + ", ".join(sorted(
            live[live.category == "Unmapped"].product_type.unique())) + ". Add them to "
            "CATEGORY_MAP in src/config.py or rename them in Shopify.")
    if len(issues):
        issues.to_csv(out_tables / "listing_fixes.csv", index=False)
        per_item = (issues.groupby(["Item", "Category", "Link"]).Problem
                    .apply(lambda x: ", ".join(x)).reset_index())
        per_item["Item"] = [f'<a href="{html.escape(l)}">{html.escape(t)}</a>'
                            for t, l in zip(per_item.Item, per_item.Link)]
        per_item["Category"] = per_item.Category.map(html.escape)
        per_item["To fix"] = per_item.Problem.map(html.escape)
        s.table("Fix list (also saved as tables/listing_fixes.csv)",
                per_item[["Item", "Category", "To fix"]], 40, escape=False)
    return s, {"pass_all": len(live) - n_bad, "checked": len(live), "pct": pct.to_dict()}


def m3_funnel(con, charts, as_of, launch_date=None):
    s = Section(3, "Visitors and checkout")
    d = pd.read_sql("SELECT * FROM sessions_daily", con)
    for c in d.columns[1:]:
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
    d["day"] = pd.to_datetime(d["day"])
    if launch_date and launch_date.lower() != "none":
        d = d[d.day >= pd.Timestamp(launch_date)]
    first = d.loc[d.sessions > 0, "day"].min() if (d.sessions > 0).any() else None
    d = d[d.day >= first] if first is not None else d
    tot = d.drop(columns="day").sum()
    orders = pd.read_sql("SELECT * FROM orders", con)
    for c in ["cancelled_at", "cancel_reason", "gateway", "financial_status", "order_name"]:
        orders[c] = orders[c].fillna("").astype(str)
    placed, cancelled = len(orders), (orders.cancelled_at.fillna("") != "").sum()
    m = {"sessions": int(tot.sessions), "orders": placed, "cancelled": int(cancelled)}
    if tot.sessions:
        s.bullet(f"Since {first:%d %b %Y}: **{int(tot.sessions)} visits**, "
                 f"{int(tot.sessions_with_cart_additions)} added to cart, "
                 f"{int(tot.sessions_that_reached_checkout)} reached checkout, "
                 f"{int(tot.sessions_that_completed_checkout)} completed an order "
                 f"(**{100 * tot.sessions_that_completed_checkout / tot.sessions:.1f}%** of visits).")
        if tot.sessions_that_reached_checkout:
            rate = tot.sessions_that_completed_checkout / tot.sessions_that_reached_checkout
            m["checkout_completion"] = rate
            s.bullet(f"Only **{100 * rate:.0f}%** of visits that reach checkout finish the order. "
                     "With manual payments (bank, JazzCash, EasyPaisa) this is the step to watch.")
        steps = ["sessions", "sessions_with_cart_additions", "sessions_that_reached_checkout",
                 "sessions_that_completed_checkout"]
        names = ["Visits", "Added to cart", "Reached checkout", "Ordered"]
        fig, axes = plt.subplots(1, 2, figsize=(11, 3.5), gridspec_kw={"width_ratios": [1, 1.4]})
        ax = axes[0]
        bars = ax.bar(names, [tot[c] for c in steps], color=BLUE, width=0.6)
        for b in bars:
            ax.annotate(f"{int(b.get_height())}", (b.get_x() + b.get_width() / 2, b.get_height()),
                        ha="center", va="bottom", fontsize=9, xytext=(0, 2), textcoords="offset points")
        ax.set_title("Visitor funnel"); ax.grid(axis="x", visible=False)
        ax.tick_params(axis="x", labelsize=8.5)
        ax = axes[1]
        ax.plot(d.day, d.sessions, color=BLUE, lw=2)
        ax.set_title("Visits per day"); ax.set_ylim(bottom=0)
        ax.xaxis.set_major_locator(matplotlib.dates.AutoDateLocator(minticks=3, maxticks=8))
        ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d %b"))
        s.chart(save_and_embed(fig, charts, "03_funnel"))
    t = pd.read_sql("SELECT * FROM traffic_sources", con)
    if len(t):
        t["sessions"] = pd.to_numeric(t.sessions)
        src = t.groupby("referrer_source").sessions.sum().sort_values(ascending=False)
        dev = t.groupby("session_device_type").sessions.sum()
        s.bullet("Traffic sources (all recorded visits): " + ", ".join(f"{k} {100 * v / src.sum():.0f}%" for k, v in src.items())
                 + f". Mobile is {100 * dev.get('mobile', 0) / dev.sum():.0f}% of visits.")
    if placed:
        s.bullet(f"Orders placed: {placed}; cancelled: {cancelled}"
                 + (" (" + ", ".join(f"{k.lower()} {v}" for k, v in orders.cancel_reason[
                     orders.cancel_reason != ""].value_counts().items()) + ")" if cancelled else "") + ".")
        gw = orders.gateway.fillna("").str.split("|").explode().value_counts()
        s.bullet("Payment methods used: " + ", ".join(f"{k} {v}" for k, v in gw.items() if k) + ".")
        now = pd.Timestamp(as_of)
        o = orders.copy()
        o["age_h"] = (now - pd.to_datetime(o.created_at)).dt.total_seconds() / 3600
        due = o[(o.financial_status.isin(["PENDING", "AUTHORIZED", "PARTIALLY_PAID"]))
                & (o.cancelled_at.fillna("") == "")]
        late = due[due.age_h > C.PAYMENT_DEADLINE_HOURS]
        if len(late):
            s.bullet(f"**{len(late)} unpaid order(s) are past the {C.PAYMENT_DEADLINE_HOURS}-hour "
                     "payment deadline** and should be followed up or cancelled: "
                     + ", ".join(late.order_name) + ".")
        elif len(due):
            s.bullet(f"{len(due)} order(s) awaiting payment, still within the deadline.")
        else:
            s.bullet("No orders are waiting for payment.")
    return s, m


def m4_aging(con, charts, out_tables):
    s = Section(4, "Stock aging & markdowns")
    live = pd.read_sql("SELECT * FROM live_stock", con)
    if live.empty:
        return s, {}
    labels = [b[2] for b in C.AGE_BUCKETS]
    live["age_bucket"] = pd.cut(live.days_listed, [b[0] - .5 for b in C.AGE_BUCKETS] + [10**7],
                                labels=labels)
    agg = live.groupby("age_bucket", observed=False).agg(items=("product_id", "count"),
                                                         value=("price", "sum")).reindex(labels)
    s.bullet(f"Average live item has been listed **{live.days_listed.mean():.0f} days**; oldest "
             f"{live.days_listed.max():.0f} days.")
    fig, ax = plt.subplots(figsize=(8, 3.3))
    bars = ax.bar(labels, agg["items"], color=[BLUE, BLUE, ORANGE, ORANGE], width=0.6)
    for b, v in zip(bars, agg.value):
        ax.annotate(f"{int(b.get_height())} items\n{rs(v)}", (b.get_x() + b.get_width() / 2,
                    b.get_height()), ha="center", va="bottom", fontsize=8.5, xytext=(0, 2),
                    textcoords="offset points")
    ax.set_title("Live stock by days since listed"); ax.grid(axis="x", visible=False)
    ax.set_ylim(0, max(agg["items"].max(), 1) * 1.35)
    s.chart(save_and_embed(fig, charts, "04_stock_age"))

    def markdown(days):
        for min_days, pct in C.MARKDOWN_RULES:
            if days >= min_days:
                return pct
        return 0.0
    live["markdown"] = live.days_listed.apply(markdown)
    md = live[live.markdown > 0].copy()
    if len(md):
        md["new_price"] = (md.price * (1 - md.markdown)).round(-1)
        md["margin_after"] = md.new_price - md.unit_cost
        out = md[["title", "category", "days_listed", "price", "new_price", "unit_cost", "margin_after"]]
        out = out.sort_values("days_listed", ascending=False)
        out.to_csv(out_tables / "markdown_candidates.csv", index=False)
        below_cost = (md.margin_after < 0).sum()
        s.bullet(f"**{len(md)} item(s)** qualify for a markdown under the current rules"
                 + (f" ({below_cost} would sell below cost: check before discounting)." if below_cost else "."))
        s.table("Markdown candidates", out.rename(columns={
            "title": "Item", "category": "Category", "days_listed": "Days listed", "price": "Price",
            "new_price": "Suggested price", "unit_cost": "Cost", "margin_after": "Margin after"}))
    else:
        rules = ", ".join(f"{int(p * 100)}% off after {d} days" for d, p in sorted(C.MARKDOWN_RULES))
        s.bullet(f"No item is old enough for a markdown yet (rules: {rules}).")
    return s, {"avg_age": live.days_listed.mean()}


def m5_time_to_sell(con, charts, out_tables):
    items = pd.read_sql("SELECT * FROM items WHERE price IS NOT NULL", con)
    sold = items[items.is_sold == 1]
    need = C.MIN_SALES_SELL_THROUGH
    if len(sold) < need:
        s = Section(5, "Time to sell", "locked", f"Unlocks at {need} sold items ({len(sold)}/{need} so far)")
        s.bullet(f"Needs at least {need} sold items to estimate reliably; {len(sold)} so far.")
        if len(sold):
            t = sold[["title", "category", "price", "days_listed"]].rename(columns={
                "title": "Sold item", "category": "Category", "price": "Price",
                "days_listed": "Days to sell"})
            s.table("Sales so far", t)
        return s, {"sold": len(sold)}

    s = Section(5, "Time to sell")
    km_all = kaplan_meier(items.days_listed, items.is_sold)
    med = km_median(km_all)
    s.bullet(f"{len(sold)} items sold. Half of all listed items sell within **"
             + (f"{med:.0f} days**." if pd.notna(med) else "the period observed** (not reached yet).")
             + f" {100 * (1 - km_at(km_all, 30)):.0f}% sell within 30 days.")
    s.bullet("Method: Kaplan-Meier survival analysis, so items still for sale count as "
             "'not sold yet' instead of being dropped (dropping them would make selling look faster).")

    rows = []
    fig, ax = plt.subplots(figsize=(8.5, 4))
    for c in CATS:
        g = items[items.category == c]
        if len(g) < 5 or g.is_sold.sum() < 2:
            continue
        km = kaplan_meier(g.days_listed, g.is_sold)
        tt = np.r_[0, km.t, g.days_listed.max()]
        ss = np.r_[1, km.unsold, km.unsold.iloc[-1] if len(km) else 1]
        ax.step(tt, 100 * (1 - ss), where="post", color=CAT_COLORS[c], lw=2, label=c)
    for dim, label in [("category", "Category"), ("price_band", "Price band"),
                       ("brand", "Brand"), ("size", "Size"), ("gender", "Department")]:
        for v, g in items.groupby(dim):
            if len(g) < 5:
                continue
            km = kaplan_meier(g.days_listed, g.is_sold)
            rows.append({"Group": label, "Value": v, "Items listed": len(g), "Sold": int(g.is_sold.sum()),
                         "Sold within 30 days %": 100 * (1 - km_at(km, 30)),
                         "Median days to sell": km_median(km)})
    ax.set_title("Share of items sold, by days since listing")
    ax.set_xlabel("Days since listed"); ax.set_ylabel("% sold"); ax.set_ylim(0, 100)
    ax.legend(frameon=False)
    s.chart(save_and_embed(fig, charts, "05_time_to_sell"))
    res = pd.DataFrame(rows)
    res.to_csv(out_tables / "time_to_sell.csv", index=False)
    s.table("Sell-through by group (groups with 5+ items)",
            res.sort_values(["Group", "Sold within 30 days %"], ascending=[True, False]), 40)
    return s, {"sold": len(sold), "median_days": med, "sold_30": 1 - km_at(km_all, 30)}


def m6_sourcing(con, charts, out_tables):
    items = pd.read_sql("SELECT * FROM items WHERE price IS NOT NULL", con)
    sold = items[items.is_sold == 1]
    need = C.MIN_SALES_SOURCING
    if len(sold) < need:
        s = Section(6, "Sourcing guide", "locked", f"Unlocks at {need} sold items ({len(sold)}/{need} so far)")
        s.bullet(f"Needs at least {need} sold items to compare what sells best; {len(sold)} so far.")
        s.bullet("Tip: keep filling in 'Cost per item' in Shopify. This module ranks stock by "
                 "profit, not just speed, and needs costs to do it.")
        return s, {}

    s = Section(6, "Sourcing guide")
    items["sale_price"] = items.sold_price.fillna(items.price)
    items["margin"] = items.sale_price - items.unit_cost
    rows = []
    for dim, label in [("category", "Category"), ("brand", "Brand"), ("size", "Size"),
                       ("price_band", "Price band")]:
        for v, g in items.groupby(dim):
            if len(g) < 5:
                continue
            km = kaplan_meier(g.days_listed, g.is_sold)
            p30 = 1 - km_at(km, 30)
            gs = g[(g.is_sold == 1) & g.unit_cost.notna()]
            mrg = gs.margin.mean() if len(gs) else (g.price - g.unit_cost).mean()
            rows.append({"Group": label, "Value": v, "Items": len(g), "Sold": int(g.is_sold.sum()),
                         "Sold in 30d %": 100 * p30, "Avg profit per sale": mrg,
                         "Expected profit per item stocked (30d)": p30 * mrg if pd.notna(mrg) else np.nan})
    r = pd.DataFrame(rows)
    r.to_csv(out_tables / "sourcing_guide.csv", index=False)
    score = "Expected profit per item stocked (30d)"
    for grp in ["Category", "Brand", "Size"]:
        g = r[(r.Group == grp) & r[score].notna()].sort_values(score, ascending=False)
        if len(g) >= 2:
            best, worst = g.iloc[0], g.iloc[-1]
            s.bullet(f"{grp}: **buy more {best.Value}** ({rs(best[score])} expected profit per piece "
                     f"within 30 days); **buy less or pay less for {worst.Value}** ({rs(worst[score])}).")
    s.bullet("Expected profit per item stocked = chance it sells within 30 days x average profit "
             "per sale. It rewards stock that is both quick to sell and profitable.")
    sc = items[(items.is_sold == 1)]
    fig, ax = plt.subplots(figsize=(8.5, 4))
    for c in CATS:
        g = sc[sc.category == c]
        if len(g):
            ax.scatter(g.sale_price, g.days_listed, s=40, color=CAT_COLORS[c], label=c, alpha=.85,
                       edgecolor="white", linewidth=1)
    ax.set_title("Sold items: price vs days to sell")
    ax.set_xlabel(f"Sale price ({C.CURRENCY})"); ax.set_ylabel("Days to sell")
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.legend(frameon=False)
    s.chart(save_and_embed(fig, charts, "06_price_vs_days"))
    s.table("Ranking (groups with 5+ items)", r.sort_values(["Group", score], ascending=[True, False]), 40)
    return s, {}


# =========================================================================== report
CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#191919;max-width:1000px;
margin:32px auto;padding:0 20px;line-height:1.5;background:#fafaf8}
h1{margin:0;font-size:28px} .sub{color:#666;margin:4px 0 24px}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:600}
.on{background:#e3f3ec;color:#0b6b4a}.off{background:#f1f1f1;color:#666}.demo{background:#fff2d6;color:#8a5a00}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0 28px}
.kpi{background:#fff;border:1px solid #e6e6e6;border-radius:10px;padding:14px}
.kpi b{display:block;font-size:22px}.kpi span{color:#666;font-size:13px}
section{background:#fff;border:1px solid #e6e6e6;border-radius:12px;padding:20px 24px;margin:0 0 18px}
section h2{margin:0 0 8px;font-size:19px} section.locked{opacity:.85}
ul{padding-left:20px} li{margin:4px 0} img{max-width:100%;margin:10px 0}
h4{margin:18px 0 6px;font-size:14px;color:#444}
table.t{border-collapse:collapse;width:100%;font-size:12.5px}
table.t th{text-align:left;border-bottom:2px solid #e6e6e6;padding:5px 6px;color:#444}
table.t td{border-bottom:1px solid #f0f0f0;padding:4px 6px}
.foot{color:#888;font-size:12px;margin-top:24px}
"""


def md_to_html(text):
    out = html.escape(text)
    parts = out.split("**")
    return "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))


def write_report(sections, kpis, label, as_of, out: Path):
    head = (f'<span class="badge demo">{html.escape(label)}</span> ' if label else "")
    k = "".join(f'<div class="kpi"><b>{html.escape(v)}</b><span>{html.escape(n)}</span></div>'
                for n, v in kpis)
    body = []
    for s in sections:
        chip = (f'<span class="badge on">Active</span>' if s.status == "active"
                else f'<span class="badge off">Locked: {html.escape(s.note)}</span>')
        bl = "".join(f"<li>{md_to_html(b)}</li>" for b in s.bullets)
        body.append(f'<section class="{s.status}"><h2>{s.num}. {html.escape(s.title)} {chip}</h2>'
                    f'<ul>{bl}</ul>{"".join(s.blocks)}</section>')
    page = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>LuxLens report</title>"
            f"<style>{CSS}</style></head><body><h1>LuxLens</h1>"
            f"<div class='sub'>{head}Resale decision report for Lux Wear · data as of {as_of[:10]}</div>"
            f"<div class='kpis'>{k}</div>{''.join(body)}"
            f"<div class='foot'>Generated by LuxLens (src/luxlens.py). Customer personal data is "
            f"never downloaded.</div></body></html>")
    (out / "luxlens_report.html").write_text(page, encoding="utf-8")
    md = [f"# LuxLens findings ({label or 'live store'}, data as of {as_of[:10]})", ""]
    for s in sections:
        md.append(f"## {s.num}. {s.title}" + ("" if s.status == "active" else f" (locked: {s.note})"))
        md += [f"- {b}" for b in s.bullets] + [""]
    (out / "findings.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", default=ROOT / "data" / "raw", type=Path)
    p.add_argument("--out", default=ROOT / "outputs", type=Path)
    p.add_argument("--label", default="", help='e.g. "DEMO DATA"')
    p.add_argument("--launch-date", default=C.LAUNCH_DATE,
                   help="ignore visits before this date; 'none' keeps all (use for demo data)")
    p.add_argument("--as-of", default=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    a = p.parse_args()
    charts, tables = a.out / "charts", a.out / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    con = build_db(a.data, a.out / "luxlens.db", a.as_of)

    s1, k1 = m1_catalogue(con, charts)
    s2, k2 = m2_quality(con, charts, tables)
    s3, k3 = m3_funnel(con, charts, a.as_of, a.launch_date)
    s4, _ = m4_aging(con, charts, tables)
    s5, k5 = m5_time_to_sell(con, charts, tables)
    s6, _ = m6_sourcing(con, charts, tables)
    pd.read_sql("SELECT * FROM items", con).to_csv(tables / "items.csv", index=False)
    kpis = [("Live items", f"{k1.get('live_items', 0)}"),
            ("Stock value (list price)", rs(k1.get("stock_value", 0))),
            ("Items sold", f"{k5.get('sold', 0)}"),
            ("Listings passing all checks", f"{k2.get('pass_all', 0)}/{k2.get('checked', 0)}")]
    write_report([s1, s2, s3, s4, s5, s6], kpis, a.label, a.as_of, a.out)
    print(f"\nReport: {a.out / 'luxlens_report.html'}")


if __name__ == "__main__":
    main()
