"""
LuxLens settings: the business rules live here, so they can be changed without
touching the analysis code.
"""
STORE_URL = "https://luxwearstore.com"
CURRENCY = "Rs"

# Visits before this date (testing before the public launch) are left out of the funnel
LAUNCH_DATE = "2026-12-18"

# Shopify product type -> Lux Wear catalogue category (Jackets, Tops, Bottoms, Shoes, Others)
CATEGORY_MAP = {
    "jacket": "Jackets", "jackets": "Jackets", "coat": "Jackets", "parka": "Jackets",
    "puffer": "Jackets", "windbreaker": "Jackets", "gilet": "Jackets", "vest": "Jackets",
    "hoodie": "Tops", "sweatshirt": "Tops", "pullover": "Tops", "track top": "Tops",
    "training top": "Tops", "running top": "Tops", "t-shirt": "Tops", "shirt": "Tops",
    "top": "Tops", "tops": "Tops", "polo": "Tops", "fleece": "Tops", "jersey": "Tops",
    "trousers": "Bottoms", "trouser": "Bottoms", "shorts": "Bottoms", "joggers": "Bottoms",
    "pants": "Bottoms", "jeans": "Bottoms", "bottoms": "Bottoms", "leggings": "Bottoms",
    "shoes": "Shoes", "shoe": "Shoes", "boots": "Shoes", "sneakers": "Shoes", "trainers": "Shoes",
    "raincoat": "Others", "bag": "Others", "backpack": "Others", "accessories": "Others",
    "others": "Others", "cap": "Others", "gloves": "Others", "trekking poles": "Others",
}

# Measurements a listing should have, by category (Shopify "custom" metafield keys)
REQUIRED_MEASUREMENTS = {
    "Jackets": ["chest", "length", "sleeve"],
    "Tops": ["chest", "length", "sleeve"],
    "Bottoms": ["waist", "length"],
    "Shoes": ["size_eu"],
    "Others": [],
}
MIN_IMAGES = 4

# A listing should sit in a collection for its category, or shoppers browsing by
# category won't find it. Any of these words in a collection name counts.
CATEGORY_COLLECTION_WORDS = {
    "Jackets": ["Jackets"], "Tops": ["Tops"], "Bottoms": ["Bottoms", "Trousers"],
    "Shoes": ["Shoes"], "Others": ["Others", "Accessories", "Gear"],
}

PRICE_BANDS = [(0, 3000, "Under 3k"), (3000, 5000, "3k-5k"), (5000, 8000, "5k-8k"),
               (8000, 10**9, "8k+")]

# Stock aging and markdown rules (days since listed -> suggested discount)
AGE_BUCKETS = [(0, 14, "0-14 days"), (15, 30, "15-30 days"), (31, 60, "31-60 days"),
               (61, 10**6, "60+ days")]
MARKDOWN_RULES = [(75, 0.20), (45, 0.10)]   # checked in order: 75+ days -> 20% off, 45+ -> 10%

# Modules that need sales history switch on at these numbers of sold items
MIN_SALES_SELL_THROUGH = 15
MIN_SALES_SOURCING = 30

# Unpaid manual-payment orders are cancelled after this many hours (store rule)
PAYMENT_DEADLINE_HOURS = 24
