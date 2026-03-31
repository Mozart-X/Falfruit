from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0013_herophoto'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitesettings',
            name='show_logo_text',
            field=models.BooleanField(
                default=True,
                help_text='Show the company name text next to the logo in the navbar. Uncheck to display the logo image only.',
            ),
        ),
    ]
