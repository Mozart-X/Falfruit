from django.db import migrations


DEFAULTS = [
    # slug-key, label, icon, color
    ("fresh", "Fresh", "🌱", "#2e9e4f"),
    ("sale",  "Sale",  "🔥", "#d2691e"),
    ("new",   "New",   "✨", "#7c3aed"),
]


def seed(apps, schema_editor):
    ProductBadge = apps.get_model("core", "ProductBadge")
    Product      = apps.get_model("core", "Product")
    mapping = {}
    for i, (key, label, icon, color) in enumerate(DEFAULTS):
        obj, _ = ProductBadge.objects.get_or_create(
            label=label, defaults={"icon": icon, "color": color, "order": i, "is_active": True})
        mapping[key] = obj
    # Move every product's existing badge onto the new FK so nothing is lost.
    for key, obj in mapping.items():
        Product.objects.filter(badge=key, custom_badge__isnull=True).update(custom_badge=obj)


def unseed(apps, schema_editor):
    ProductBadge = apps.get_model("core", "ProductBadge")
    ProductBadge.objects.filter(label__in=[d[1] for d in DEFAULTS]).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0058_productbadge_product_custom_badge")]
    operations = [migrations.RunPython(seed, unseed)]
