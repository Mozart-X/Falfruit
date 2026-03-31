"""
Migrate Product.price from a free-text CharField ("Rs. 350/kg")
to a PositiveIntegerField (350) and a new `unit` CharField ("kg").

Includes a RunPython data migration so existing rows are converted.
"""
import re
from django.db import migrations, models


def _parse_price(price_str):
    """Extract (amount: int, unit: str) from strings like 'Rs. 350/kg'."""
    price_str = (price_str or "").strip()
    match = re.search(r"(\d+)", price_str)
    amount = int(match.group(1)) if match else 0
    parts = price_str.split("/", 1)
    unit = parts[1].strip() if len(parts) > 1 else "kg"
    return amount, unit


def migrate_prices_forward(apps, schema_editor):
    Product = apps.get_model("core", "Product")
    for product in Product.objects.all():
        amount, unit = _parse_price(product.price_str)
        product.price = amount
        product.unit = unit
        product.save()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0017_remove_numbered_verbose_names"),
    ]

    operations = [
        # 1. Rename the old CharField out of the way
        migrations.RenameField(
            model_name="product",
            old_name="price",
            new_name="price_str",
        ),
        # 2. Add the unit field
        migrations.AddField(
            model_name="product",
            name="unit",
            field=models.CharField(
                default="kg",
                help_text="Unit label shown after price, e.g. 'kg', 'punnet', 'piece'",
                max_length=30,
            ),
        ),
        # 3. Add the new price field (nullable so the data migration can populate it)
        migrations.AddField(
            model_name="product",
            name="price",
            field=models.PositiveIntegerField(null=True, blank=True),
        ),
        # 4. Populate price + unit from the old price_str
        migrations.RunPython(migrate_prices_forward, migrations.RunPython.noop),
        # 5. Make price non-nullable
        migrations.AlterField(
            model_name="product",
            name="price",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Price in Rs. (whole number, e.g. 350)",
            ),
        ),
        # 6. Drop the temporary old field
        migrations.RemoveField(
            model_name="product",
            name="price_str",
        ),
    ]
