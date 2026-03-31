from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0012_herovideo_device'),
    ]

    operations = [
        migrations.CreateModel(
            name='HeroPhoto',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('photo', models.ImageField(help_text='JPG/PNG. Auto-optimised to 1920×1080 max.', upload_to='hero/photos/')),
                ('label', models.CharField(blank=True, help_text='Internal label only', max_length=100)),
                ('device', models.CharField(
                    choices=[('all', 'All devices'), ('desktop', 'Desktop only'), ('mobile', 'Mobile only (≤768px)')],
                    default='all', max_length=10,
                )),
                ('is_active', models.BooleanField(default=True)),
                ('order', models.PositiveSmallIntegerField(default=0)),
            ],
            options={'ordering': ['order'], 'verbose_name': 'Hero Photo', 'verbose_name_plural': 'Hero Photos'},
        ),
    ]
