from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="WebSession",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("session_key", models.CharField(max_length=64, unique=True)),
                ("user_sub", models.CharField(db_index=True, max_length=64)),
                ("username", models.CharField(max_length=255)),
                ("display_name", models.CharField(max_length=255)),
                ("job_roles", models.JSONField(default=list)),
                ("access_token_enc", models.BinaryField()),
                ("refresh_token_enc", models.BinaryField()),
                ("access_expires_at", models.DateTimeField()),
                ("auth_time", models.DateTimeField(null=True)),
                ("created_at", models.DateTimeField()),
                ("last_seen_at", models.DateTimeField()),
                ("expires_at", models.DateTimeField(db_index=True)),
            ],
        ),
    ]
