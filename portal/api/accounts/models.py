"""The web session: the server side of the cookie ifp_<cell>_session (data-model.md, section 7).

The cookie value itself is never stored: session_key is its SHA-256 (64 lower-case hex). The
Keycloak tokens are stored encrypted (accounts/crypto.py). The display copy (sub, names, job
roles) is shown on the screen and decides nothing.
"""

from django.db import models


class WebSession(models.Model):
    session_key = models.CharField(max_length=64, primary_key=True)
    user_sub = models.CharField(max_length=64)
    display_name = models.CharField(max_length=200, null=True)
    username = models.CharField(max_length=150, null=True)
    job_roles = models.JSONField()
    access_token_enc = models.BinaryField()
    refresh_token_enc = models.BinaryField()
    access_expires_at = models.DateTimeField()
    auth_time = models.DateTimeField()
    created_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    expires_at = models.DateTimeField()

    class Meta:
        db_table = "accounts_websession"
