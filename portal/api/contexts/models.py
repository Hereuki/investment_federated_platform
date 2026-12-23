"""The last working context a person used (data-model.md, section 7). An id that only preselects."""

from django.db import models


class LastContext(models.Model):
    user_sub = models.CharField(max_length=64, primary_key=True)
    context_id = models.CharField(max_length=64)
    updated_at = models.DateTimeField(null=True)

    class Meta:
        db_table = "contexts_lastcontext"
