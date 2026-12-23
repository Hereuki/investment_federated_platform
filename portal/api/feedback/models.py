"""Feedback on a turn: a rating plus a category, one row per person and turn (data-model.md, 7).
There is no free text."""

from django.db import models

CATEGORIES = ("helpful", "wrong", "stale", "missing_source", "should_not_see")


class Feedback(models.Model):
    id = models.BigAutoField(primary_key=True)
    turn_id = models.CharField(max_length=40)
    owner_sub = models.CharField(max_length=64)
    rating = models.SmallIntegerField()
    category = models.CharField(max_length=24)
    created_at = models.DateTimeField()

    class Meta:
        db_table = "feedback_feedback"
        constraints = [
            models.CheckConstraint(condition=models.Q(rating__in=(-1, 1)), name="feedback_rating_is_plus_or_minus_one"),
            models.CheckConstraint(condition=models.Q(category__in=CATEGORIES), name="feedback_category_is_known"),
        ]
