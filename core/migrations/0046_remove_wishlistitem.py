from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0045_smssettings_otp"),
    ]

    operations = [
        migrations.DeleteModel(
            name="WishlistItem",
        ),
    ]
