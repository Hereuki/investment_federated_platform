from django.db import models


class WebSession(models.Model):
    """One signed-in browser (portal.md, 5.3). The cookie value is stored only as its SHA-256;
    the Keycloak tokens only encrypted (AES-256-GCM, token-enc.key). No ID token is kept."""

    session_key = models.CharField(max_length=64, unique=True)
    user_sub = models.CharField(max_length=64, db_index=True)
    username = models.CharField(max_length=255)
    display_name = models.CharField(max_length=255)
    job_roles = models.JSONField(default=list)
    access_token_enc = models.BinaryField()
    refresh_token_enc = models.BinaryField()
    access_expires_at = models.DateTimeField()
    auth_time = models.DateTimeField(null=True)
    created_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
