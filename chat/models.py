from django.db import models, transaction
from django.conf import settings
from django.dispatch import receiver
from django.db.models.signals import post_delete

class Chat(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chats")
    title = models.TextField(max_length=100)
    last_interaction_id = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["user", "-updated_at"])]

    def __str__ (self):
        return self.title or f"Chat {self.pk}"

class Messages(models.Model):
    chat = models.ForeignKey(Chat, on_delete=models.CASCADE, related_name="message")
    role = models.CharField(max_length=10, choices=[("user", "User"), ("assistant", "Assistant")])
    content = models.TextField()
    interaction_id = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Attachment(models.Model):
    message = models.ForeignKey(Messages, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to="media/")
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=128)
    size = models.PositiveBigIntegerField()
    gemini_file_ref = models.CharField(max_length=512, blank=True, default="")


@receiver(post_delete, sender=Attachment)
def remove_attachment_file(sender, instance, **kwargs):
    transaction.on_commit(lambda: instance.file.delete(save=False))
