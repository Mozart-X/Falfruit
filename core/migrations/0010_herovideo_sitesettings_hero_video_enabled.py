from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0009_sitesettings_hero_video'),
    ]

    operations = [
        # Remove the old single hero_video field
        migrations.RemoveField(
            model_name='sitesettings',
            name='hero_video',
        ),
        # Add the enable/disable toggle
        migrations.AddField(
            model_name='sitesettings',
            name='hero_video_enabled',
            field=models.BooleanField(default=True, help_text='Switch OFF to stop playing videos and show the photo instead.'),
        ),
        # New HeroVideo model
        migrations.CreateModel(
            name='HeroVideo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('video', models.FileField(help_text='MP4 file. Portrait videos are auto-rotated to landscape.', upload_to='hero/videos/')),
                ('label', models.CharField(blank=True, help_text="Internal label only (e.g. 'Farm sunrise')", max_length=100)),
                ('is_active', models.BooleanField(default=True)),
                ('order', models.PositiveSmallIntegerField(default=0)),
            ],
            options={
                'verbose_name': 'Hero Video',
                'verbose_name_plural': 'Hero Videos',
                'ordering': ['order'],
            },
        ),
    ]
