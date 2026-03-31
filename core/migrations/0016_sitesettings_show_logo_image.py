from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0015_pricingextra'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitesettings',
            name='show_logo_image',
            field=models.BooleanField(default=True, help_text='Show the logo image in the navbar.'),
        ),
    ]
