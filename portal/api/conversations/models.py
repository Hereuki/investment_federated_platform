"""The person's own index of conversations: pointers and a generated title (data-model.md, 7).

No content: the title is "<agent name> - <context label> - <date>", made by the portal from the
platform's route and context; a person cannot edit it. A turn pointer holds ids and the last
status the portal saw; the turn's content is read from the platform every time.
"""

from django.db import models


class Conversation(models.Model):
    conversation_id = models.CharField(max_length=40, primary_key=True)
    owner_sub = models.CharField(max_length=64)
    context_id = models.CharField(max_length=64)
    agent = models.CharField(max_length=32)
    title = models.CharField(max_length=200)
    time_mode = models.CharField(max_length=8)
    as_of = models.DateField(null=True)
    known_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField()
    last_turn_at = models.DateTimeField()
    archived = models.BooleanField(default=False, db_default=False)

    class Meta:
        db_table = "conversations_conversation"
        indexes = [models.Index(fields=["owner_sub", "last_turn_at"], name="conv_owner_last_turn")]


class TurnPointer(models.Model):
    turn_id = models.CharField(max_length=40, primary_key=True)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, db_column="conversation_id",
                                     related_name="turns")
    seq = models.IntegerField()
    status = models.CharField(max_length=16)
    receipt_ref = models.CharField(max_length=40, null=True)
    created_at = models.DateTimeField()

    class Meta:
        db_table = "conversations_turnpointer"
