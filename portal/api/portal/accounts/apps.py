from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "portal.accounts"
    label = "accounts"  # tables accounts_* (data-model.md, section 7)
    default_auto_field = "django.db.models.BigAutoField"
