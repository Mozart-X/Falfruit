"""
Discount / sale pricing — the ONE place discount math lives.

Everything that shows or charges a discounted price goes through here:
  - storefront display (home / category / product pages, products_api)
  - the server-side order recompute in order_api (what the customer is CHARGED)

A product's discount is the highest currently-LIVE DiscountCampaign that covers
it, either via its category or by being picked directly. "Live" = the campaign's
switch is on and (if a start/end is set) now is inside that window.

Kept deliberately query-light: one pass over the (few) live campaigns plus one
product-id lookup per category set — no per-product queries, so it is safe to
call while rendering a full catalogue.
"""
from __future__ import annotations


def live_campaigns(now=None):
    """All DiscountCampaigns that are on AND inside their date window right now."""
    from .models import DiscountCampaign
    from django.utils import timezone

    now = now or timezone.now()
    out = []
    for c in (DiscountCampaign.objects
              .filter(is_active=True)
              .prefetch_related("categories", "products")):
        if c.starts_at and now < c.starts_at:
            continue
        if c.ends_at and now > c.ends_at:
            continue
        out.append(c)
    return out


def discount_map(now=None):
    """
    Map of product_id -> {"percent", "label", "color"} for every product that
    has a live discount. Highest percent wins on overlap.
    """
    from .models import Product

    result: dict[int, dict] = {}
    for c in live_campaigns(now=now):
        pct = int(c.percent)
        label = (c.badge_label or f"{pct}% OFF").strip()
        color = (c.badge_color or "#d02b2b").strip() or "#d02b2b"
        fg    = (c.text_color or "#ffffff").strip() or "#ffffff"

        pids = set(c.products.values_list("id", flat=True))
        cat_ids = list(c.categories.values_list("id", flat=True))
        if cat_ids:
            pids |= set(Product.objects
                        .filter(category_id__in=cat_ids, is_active=True)
                        .values_list("id", flat=True))

        for pid in pids:
            prev = result.get(pid)
            if prev is None or pct > prev["percent"]:
                result[pid] = {"percent": pct, "label": label,
                               "color": color, "text_color": fg}
    return result


def discounted_price(base_price, percent):
    """A base price minus `percent`, rounded to the nearest whole rupee, never < 0."""
    try:
        base = int(base_price)
    except (TypeError, ValueError):
        return base_price
    if not percent:
        return base
    return max(0, int(round(base * (100 - int(percent)) / 100.0)))


def apply_discounts(products, now=None):
    """
    Attach sale attributes to each product IN PLACE and return the list:
        .on_sale, .sale_percent, .sale_price, .sale_label, .sale_color, .original_price

    Always sets every attribute (on_sale False when there's no sale) so a
    template can rely on them and a re-used/cached instance never keeps a stale
    sale from a previous render.
    """
    dmap = discount_map(now=now)
    items = list(products)
    for p in items:
        p.original_price = p.price
        d = dmap.get(p.id)
        if d:
            p.on_sale        = True
            p.sale_percent   = d["percent"]
            p.sale_price     = discounted_price(p.price, d["percent"])
            p.sale_label     = d["label"]
            p.sale_color     = d["color"]
            p.sale_text_color = d["text_color"]
        else:
            p.on_sale        = False
            p.sale_percent   = 0
            p.sale_price     = p.price
            p.sale_label     = ""
            p.sale_color     = ""
            p.sale_text_color = "#ffffff"
    return items


def active_banner(now=None):
    """The first live campaign that wants a site-wide banner, or None."""
    for c in live_campaigns(now=now):
        if c.show_banner:
            return c
    return None
