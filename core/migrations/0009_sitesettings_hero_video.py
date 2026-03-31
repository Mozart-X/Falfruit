from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_sitesettings_ga4_measurement_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitesettings',
            name='hero_video',
            field=models.FileField(blank=True, help_text='Upload MP4 video for hero background — overrides the photo when set. Keep under 10MB.', null=True, upload_to='hero/'),
        ),
    ]
