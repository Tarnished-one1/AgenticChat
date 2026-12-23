import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Attachment, Chat, Messages


class Expired(Exception):
    status_code = 404


class FakeClient:
    """Stands in for Google, so the tests use no API quota."""
    def __init__(self):
        self.calls, self.fail_context = [], False
        self.files = SimpleNamespace(upload=lambda file, config: SimpleNamespace(
            uri="uri://f", name="files/f", mime_type=config["mime_type"]))
        self.interactions = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail_context and "previous_interaction_id" in kwargs:
            raise Expired()
        n = len(self.calls)
        return SimpleNamespace(id=f"i{n}", output_text=f"reply {n}")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(), SEARCH_ENABLED=False)
class ChatTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("a", password="x")
        self.other = User.objects.create_user("b", password="x")
        self.client.force_login(self.user)
        self.fake = FakeClient()
        patcher = patch("chat.views.get_client", return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, text="hi", **extra):
        return self.client.post(reverse("chat"), {"message": text, **extra})

    def test_old_chat_is_rebuilt_from_database(self):
        chat_id = self.send("first").json()["chat_id"]
        self.fake.fail_context = True
        self.assertEqual(self.send("second", chat_id=chat_id).status_code, 200)
        sent = self.fake.calls[-1]
        self.assertNotIn("previous_interaction_id", sent)
        self.assertEqual([s["type"] for s in sent["input"]],
                         ["user_input", "model_output", "user_input"])

    def test_edit_and_regenerate_drop_later_messages(self):
        chat_id = self.send("one").json()["chat_id"]
        self.send("two", chat_id=chat_id)
        first = Messages.objects.filter(role="user").order_by("id").first()
        r = self.client.post(reverse("edit_msg", args=[first.pk]), {"message": "new"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Messages.objects.count(), 2)
        r = self.client.post(reverse("regenerate_msg", args=[r.json()["message_id"]]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Messages.objects.count(), 2)

    def test_attachment_is_private_and_deleted_with_chat(self):
        f = SimpleUploadedFile("n.txt", b"secret")
        with self.captureOnCommitCallbacks(execute=True):
            chat_id = self.send("see file", files=f).json()["chat_id"]
        a = Attachment.objects.get()
        url = reverse("attachment", args=[a.pk])
        r = self.client.get(url)
        self.assertEqual(b"".join(r.streaming_content), b"secret")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.user)
        path, storage = a.file.name, a.file.storage
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("delete_chat", args=[chat_id]))
        self.assertFalse(Chat.objects.exists())
        self.assertFalse(storage.exists(path))

    def test_cannot_touch_another_users_chat(self):
        chat_id = self.send().json()["chat_id"]
        self.client.force_login(self.other)
        self.assertEqual(self.send(chat_id=chat_id).status_code, 404)