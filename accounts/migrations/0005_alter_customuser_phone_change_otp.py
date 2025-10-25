from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0004_userregistrationtemp'),
    ]

    operations = [
        migrations.AlterField(
            model_name='customuser',
            name='phone_change_otp',
            field=models.CharField(max_length=5, null=True, blank=True),
        ),
    ]

