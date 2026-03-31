from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0014_sitesettings_show_logo_text'),
    ]

    operations = [
        migrations.CreateModel(
            name='PricingExtra',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(help_text="e.g. 'Delivery Charge' or 'Premium Packaging'", max_length=100)),
                ('price', models.PositiveIntegerField(help_text='Price in Rs. (whole number)')),
                ('is_active', models.BooleanField(default=True, help_text='Uncheck to hide from the cart without deleting')),
                ('order', models.PositiveSmallIntegerField(default=0, help_text='Lower number = shown first')),
            ],
            options={
                'verbose_name': 'Cart Add-On / Extra',
                'verbose_name_plural': 'Cart Add-Ons / Extras',
                'ordering': ['order', 'name'],
            },
        ),
    ]
