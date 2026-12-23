"""A pinned answer is a pointer to one of the person's own turns (data-model.md, 7)."""

from django.db import models


class Pin(models.Model):
    id = models.BigAutoField(primary_key=True)
    owner_sub = models.CharField(max_length=64)
    turn_id = models.CharField(max_length=40)
    created_at = models.DateTimeField()

    class Meta:
        db_table = "library_pin"
        constraints = [models.UniqueConstraint(fields=["owner_sub", "turn_id"], name="library_pin_owner_turn")]
