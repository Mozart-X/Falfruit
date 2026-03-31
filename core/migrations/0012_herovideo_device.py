from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0011_feedbacksubmission'),
    ]

    operations = [
        migrations.AddField(
            model_name='herovideo',
            name='device',
            field=models.CharField(
                choices=[
                    ('all', 'All devices'),
                    ('desktop', 'Desktop only'),
                    ('mobile', 'Mobile only (≤768px) — use smaller/compressed files'),
                ],
                default='all',
                help_text='Serve this video only to the selected device type. Upload a smaller compressed MP4 for Mobile.',
                max_length=10,
            ),
        ),
    ]
