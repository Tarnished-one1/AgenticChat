import io
import os
import traceback
from functools import wraps
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST
from google import genai
from .models import Attachment, Chat, Messages

ALLOWED_TYPES = {
    ".pdf":  "application/pdf",
    ".txt":  "text/plain",
    ".md":   "text/markdown",
    ".csv":  "text/csv",
    ".xml":  "text/xml",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

MODEL_NAME = "gemini-3.5-flash-lite"
MAX_FILES = 5
MAX_FILE_SIZE = 20 * 1024 * 1024
TOOLS = [{"type": "google_search"}]


class ModelError(Exception):
    pass


class MessageGone(Exception):
    pass



def mime_for(f):
    return ALLOWED_TYPES.get(os.path.splitext(f.name)[1].lower())


def search_requested(request):
    return settings.SEARCH_ENABLED and request.POST.get("search") == "on"


def get_client():
    return genai.Client(api_key=os.getenv("API_KEY"))


def api_login_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "login required"}, status=401)
        return view(request, *args, **kwargs)
    return wrapper


def error(message, status):
    return JsonResponse({"error": message}, status=status)



def upload(client, source, mime_type):
    """source is a file path or a file-like object."""
    return client.files.upload(file=source, config={"mime_type": mime_type})


def build_content(text, uploaded_files):
    content = [{"type": "text", "text": text}] if text else []
    for u in uploaded_files:
        content.append({"type": "document", "uri": u.uri, "mime_type": u.mime_type})
    return content


def build_history(client, messages):
    """Rebuild a conversation from the database, for when Google no longer has it."""
    steps = []
    for m in messages:
        if m.role == "user":
            files = [upload(client, a.file.path, a.mime_type) for a in m.attachments.all()]
            steps.append({"type": "user_input", "content": build_content(m.content, files)})
        elif m.content:
            steps.append({"type": "model_output",
                          "content": [{"type": "text", "text": m.content}]})
    return steps


def ask_model(client, content, context_id, history, use_search=False):
    """history is a queryset of the messages that came before this one."""
    options = {"model": MODEL_NAME}
    if use_search:
        options["tools"] = TOOLS

    try:
        if context_id:
            try:
                return client.interactions.create(
                    input=content, previous_interaction_id=context_id, **options)
            except Exception as e:
                # Assumption: an expired or unknown id gives one of these codes.
                if getattr(e, "status_code", None) not in (400, 403, 404):
                    raise
                traceback.print_exc()

        steps = build_history(client, history)
        if steps:
            content = steps + [{"type": "user_input", "content": content}]
        return client.interactions.create(input=content, **options)
    except Exception as e:
        traceback.print_exc()
        raise ModelError from e



def signup(request):
    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect("check")
    else:
        form = UserCreationForm()
    return render(request, "registration/register.html", {"form": form})


@login_required
def check(request):
    chats = Chat.objects.filter(user=request.user)
    return render(request, "chat/chatpage.html",
                  {"chats": chats, "search_available": settings.SEARCH_ENABLED})



@api_login_required
@require_GET
def chat_messages(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
    msgs = chat.message.order_by("id").prefetch_related("attachments")
    data = [{
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "attachments": [{
            "name": a.original_name,
            "url": reverse("attachment", args=[a.pk]),
            "mime_type": a.mime_type,
        } for a in m.attachments.all()],
    } for m in msgs]
    return JsonResponse({"messages": data})


@login_required
@require_GET
def download_attachment(request, attachment_id):
    a = get_object_or_404(Attachment, pk=attachment_id, message__chat__user=request.user)
    try:
        handle = a.file.open("rb")
    except FileNotFoundError:
        raise Http404("file is missing")
    return FileResponse(handle, as_attachment=True, filename=a.original_name,
                        content_type=a.mime_type)


@api_login_required
@require_POST
def chat(request):
    text = request.POST.get("message", "").strip()
    files = request.FILES.getlist("files")

    if len(files) > MAX_FILES:
        return error(f"too many files (max {MAX_FILES})", 400)
    for f in files:
        if f.size > MAX_FILE_SIZE:
            return error(f"{f.name} exceeds the {MAX_FILE_SIZE // (1024 * 1024)} MB limit", 400)
        if mime_for(f) is None:
            return error(f"{f.name}: unsupported file type", 400)
    if not text and not files:
        return error("send text or at least one file", 400)

    chat_id = request.POST.get("chat_id")
    if chat_id:
        if not chat_id.isdecimal():
            return error("invalid chat id", 400)
        chat_obj = get_object_or_404(Chat, pk=chat_id, user=request.user)
        history = chat_obj.message.order_by("id")
    else:
        chat_obj = Chat(user=request.user, title=(text or files[0].name)[:100])
        history = Messages.objects.none()

    client = get_client()
    try:
        uploaded = []
        for f in files:
            uploaded.append(upload(client, io.BytesIO(f.read()), mime_for(f)))
            f.seek(0)
    except Exception:
        traceback.print_exc()
        return error("file upload to Gemini failed", 502)

    try:
        interaction = ask_model(client, build_content(text, uploaded),
                                chat_obj.last_interaction_id or None,
                                history, search_requested(request))
    except ModelError:
        return error("model call failed", 502)
    reply = interaction.output_text
    if not reply:
        return error("the model returned an empty reply", 502)

    with transaction.atomic():
        if chat_obj.pk and not Chat.objects.select_for_update().filter(pk=chat_obj.pk).exists():
            return error("chat no longer exists", 409)
        chat_obj.last_interaction_id = interaction.id
        chat_obj.save()
        user_msg = Messages.objects.create(chat=chat_obj, role="user", content=text)
        for f, u in zip(files, uploaded):
            Attachment.objects.create(
                message=user_msg, file=f, original_name=f.name[:255],
                mime_type=mime_for(f), size=f.size, gemini_file_ref=u.name)
        Messages.objects.create(chat=chat_obj, role="assistant", content=reply,
                                interaction_id=interaction.id)

    return JsonResponse({"interaction": reply, "chat_id": chat_obj.pk, "title": chat_obj.title})


@login_required
@require_POST
def delete_chat(request, chat_id):
    get_object_or_404(Chat, pk=chat_id, user=request.user).delete()
    return redirect("check")


def rerun(request, user_msg, new_text):
    """Answer user_msg again and drop everything after it. Returns (reply, message)."""
    chat_obj = user_msg.chat
    history = chat_obj.message.filter(id__lt=user_msg.id).order_by("id")
    previous = history.filter(role="assistant").last()

    client = get_client()
    try:
        uploaded = [upload(client, a.file.path, a.mime_type)
                    for a in user_msg.attachments.all()]
    except Exception as e:
        traceback.print_exc()
        raise ModelError from e

    interaction = ask_model(client, build_content(new_text, uploaded),
                            previous.interaction_id if previous else None,
                            history, search_requested(request))
    reply = interaction.output_text
    if not reply:
        raise ModelError

    with transaction.atomic():
        locked = Chat.objects.select_for_update().filter(pk=chat_obj.pk).first()
        if locked is None or not locked.message.filter(pk=user_msg.pk).exists():
            raise MessageGone
        locked.message.filter(id__gt=user_msg.id).delete()
        user_msg.content = new_text
        user_msg.save(update_fields=["content"])
        new_msg = Messages.objects.create(
            chat=locked, role="assistant", content=reply, interaction_id=interaction.id)
        locked.last_interaction_id = interaction.id
        locked.save(update_fields=["last_interaction_id", "updated_at"])

    return reply, new_msg

def rerun_response(request, user_msg, new_text):
    try:
        reply, new_msg = rerun(request, user_msg, new_text)
    except ModelError:
        return error("model call failed", 502)
    except MessageGone:
        return error("message no longer exists", 409)
    return JsonResponse({"user_message_id": user_msg.id, "message_id": new_msg.id,
                         "interaction": reply, "interaction_id": new_msg.interaction_id})


@api_login_required
@require_POST
def edit_message(request, message_id):
    new_text = request.POST.get("message", "").strip()
    if not new_text:
        return error("message cannot be empty", 400)
    user_msg = get_object_or_404(
        Messages, pk=message_id, role="user", chat__user=request.user)
    return rerun_response(request, user_msg, new_text)


@api_login_required
@require_POST
def regenerate(request, message_id):
    m = get_object_or_404(
        Messages, pk=message_id, role="assistant", chat__user=request.user)
    user_msg = m.chat.message.filter(role="user", id__lt=m.id).order_by("id").last()
    if user_msg is None:
        return error("no user message before this message", 400)
    return rerun_response(request, user_msg, user_msg.content)

    