# LuxLens: A Resale Decision Engine for a Real Thrift Store

**LuxLens connects to [Lux Wear](https://luxwearstore.com)'s live Shopify store and answers
the questions a one-of-a-kind resale business struggles with:** What's in stock and what
is it worth? Which listings are hurting sales? Where do shoppers drop off? What's getting
old and should be discounted? How fast does each kind of item sell? And what should we
buy more of at the next sourcing trip?

Lux Wear is a small Pakistani resale boutique selling pre-loved branded outdoor and
sportswear (jackets, tops, bottoms, shoes), launched online in December 2026. Every item is
a single piece, so normal retail tools built around reordering SKUs don't fit.

**Tools:** Python, Shopify Admin GraphQL API, ShopifyQL, SQLite / SQL, pandas, matplotlib,
survival analysis (Kaplan-Meier).

---

## Key findings: live store, first days after launch

*From the real store data (shared with the owner's permission; aggregates only).*

- **50 items live, worth Rs 318,500 at list price, with an expected 46% gross margin**
  where cost is recorded. Jackets (16) and shoes (12) hold most of the value.
- **The Women's section is empty.** All 50 live items are men's, although the site
  advertises a Women department.
- **Only 23 of 50 listings pass every quality check.** 15 tops and shorts are not in any
  category collection, so shoppers browsing by category can't find them. 9 items have no
  cost recorded, which blocks profit analysis.
- **Checkout is the bottleneck.** Since launch: 85 visits, 9 reached checkout, 2 orders
  (1 cancelled by the customer). 71% of visits are on mobile, and every order so far used
  EasyPaisa.
- **First sale:** a puffer jacket sold 4 days after listing.

**Actions for the store:** add the tops and shorts to category collections, fill in
"Cost per item" for every listing, stock some women's pieces, and simplify the manual
payment steps at checkout.

The time-to-sell and sourcing modules switch on automatically at 15 and 30 sales.
Until then, the demo below shows what they produce.

---

## What it looks like (demo data)

The demo simulates four months of a store like Lux Wear, so every module is switched on.

![LuxLens report](images/demo_report_top.png)

![Time to sell by category](images/05_time_to_sell.png)

![Price vs days to sell](images/06_price_vs_days.png)

---

## The six modules

| # | Module | Answers | Needs |
|---|---|---|---|
| 1 | Catalogue snapshot | Stock value, margin, category, size, brand and department mix | Products |
| 2 | Listing quality audit | Which listings lack collections, measurements, photos, costs or SEO, with a fix list | Products |
| 3 | Visitors & checkout | Funnel, traffic sources, cancellations, **unpaid orders past the 24-hour deadline** | Analytics + orders |
| 4 | Stock aging & markdowns | How old stock is, how much money is tied up, which items to discount and to what price (and whether that's below cost) | Products |
| 5 | Time to sell | How fast each category, brand, size and price band sells | **15+ sales** |
| 6 | Sourcing guide | What to buy more or less of, ranked by **expected profit per item stocked** | **30+ sales** |

## Decisions worth knowing (interviewers ask about these)

| Decision | Why |
|---|---|
| **Kaplan-Meier survival analysis** for time to sell | Unsold items are "not sold yet", not failures. Averaging only sold items makes selling look faster than it is. |
| Modules **switch on at 15 and 30 sales** | Honest about small data: no rankings from 2 sales. The report shows the progress instead. |
| Rank sourcing by **P(sells in 30 days) x profit per sale** | The fastest seller isn't always the most profitable, and the highest margin is no use if it sits for months. |
| **Business rules in one file** (`src/config.py`) | Category map, markdown rules and the payment deadline change without touching the analysis code. |
| **No customer personal data** is downloaded | Names, phones, emails and addresses aren't needed for these decisions, so they're never pulled. |
| Credentials in `.env`, real data git-ignored | The store's data and keys never reach GitHub. A demo generator lets anyone run the project. |
| Metric definitions in `sql/01_model.sql` | "Sold", "listed", "days listed" and "margin" are defined once and used everywhere. |

---

## How to run it

```bash
pip install -r requirements.txt
```

**Try it with demo data (no store access needed):**
```bash
python src/make_demo_data.py
python src/luxlens.py --data data/demo --out outputs_demo --label "DEMO DATA" --launch-date none
```
Open `outputs_demo/luxlens_report.html` in a browser.

**Run it on the live store:**
1. The store owner creates an app in the **Shopify Dev Dashboard** with read access to
   products, orders, inventory and reports, installs it on the store, and copies its
   **Client ID** and **Client secret**.
2. Copy `.env.example` to `.env` and fill in the store name and the two values.
3. Run:
   ```bash
   python src/fetch_data.py     # downloads products, orders and visitor stats
   python src/luxlens.py        # builds the report in outputs/
   ```

## Project structure

```
src/config.py          business rules (categories, markdowns, thresholds)
src/fetch_data.py      Shopify API -> data/raw/*.csv (no customer personal data)
src/make_demo_data.py  realistic demo store in the same format
sql/01_model.sql       one clean row per item: category, size, sold, days listed, margin
src/luxlens.py         the six modules -> outputs/luxlens_report.html + findings.md
```

## Roadmap

- **Photo-to-listing intake:** draft a listing (title, category, condition notes, SEO
  text) from product photos.
- **Price recommendation model** once there are 100+ sales.
- **Review tracking** from WhatsApp messages, the store's main source of customer feedback.
