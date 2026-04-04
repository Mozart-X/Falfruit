from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0028_new_features'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitesettings',
            name='login_bg',
            field=models.ImageField(blank=True, help_text='Background photo for the login/register page. Landscape, 1920×1080 recommended.', null=True, upload_to='login/'),
        ),
    ]
