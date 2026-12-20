from django.views.decorators.http import require_POST, require_GET
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from google import genai
from .models import Chat, Messages, Attachmnet
from django.db import transaction
import os
import io
import traceback

ALLOWED_MIME_TYPES = {
    "text/plain",
    "applicaton/pdf"
}

MAX_FILES = 5
MAX_FILE_SIZE = 20 * 1024 * 1024

GUEST_USER = "guest"

def check(request):
    chats = Chat.objects.filter(user=GUEST_USER)
    # chats = Chat.objects.filter(user=request.user)
    return render(request, "chat/chatpage.html", {"chats": chats})

@require_GET
def chat_messages(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=GUEST_USER)
    # chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
    msgs = Messages.objects.filter(chat=chat).order_by("id").prefetch_related("attachments")
    data = [{"id": m.id, "role": m.role, "content": m.content, "attachments": [{
        "name": a.original_name, "url": a.file.url, "mime_type": a.mime_type
        } for a in m.attachments.all()],
        } for m in msgs]
    return JsonResponse({"messages": data})

@require_POST
def chat(request):
    secret_key = os.getenv("API_KEY")
    client = genai.Client(api_key=secret_key)
    user_message = request.POST.get("message", "").strip()
    files = request.FILES.getlist("files")

    if len(files) > MAX_FILES:
        return JsonResponse({"error": f"too many files (max {MAX_FILES} are allowed)"}, status=400)

    for f in files:
        if f.size > MAX_FILE_SIZE:
            return JsonResponse({"error": f"{f.name} exeeds the {MAX_FILE_SIZE // (1024 * 1024)} file size limite"}, status=400)

        if f.content_type not in ALLOWED_MIME_TYPES:
            return JsonResponse({"error": f"{f.name}: unsupported file type {f.content_type}"}, status=400)

    if not user_message and not files:
        return JsonResponse({"error": f"send text or at least one flle"}, status=400)

    chat_id = request.POST.get("chat_id")

    if chat_id:
        # chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
        chat = get_object_or_404(Chat, pk=chat_id, user=GUEST_USER)
    else:
        # chat = Chat(user=request.user, title=user_message[:100])
        title = user_message[:100] or files[0].name
        chat = Chat(user=GUEST_USER, title=title)

    uploaded_files = []
    try:
        for f in files:
            data = io.BytesIO(f.read())
            uploaded = client.files.upload(
                file = data,
                config = {"mime_type": f.content_type},
            )
            uploaded_files.append(uploaded)
            f.seek(0)
    except Exception:
        traceback.print_exc()
        return JsonResponse({"error": f"file upload to gemini failed"}, status=502)

    interaction_input = []
    if user_message:
        interaction_input.append({"type": "text", "text": user_message})
    for uploaded in uploaded_files:
        interaction_input.append({"type": "document", "uri": uploaded.uri, "mime_type": uploaded.mime_type})

    try:
        interaction = client.interactions.create(
            model = "gemini-3.5-flash-lite",
            input = interaction_input,
            previous_interaction_id=chat.last_interaction_id or None
        )

        reply_text = interaction.output_text
    except Exception:
        return JsonResponse({"error": "Model call failed"}, status=502)

    with transaction.atomic():
        chat.last_interaction_id = interaction.id
        chat.save()

        user_msg = Messages.objects.create(chat=chat, role="user", content=user_message)

        for f, uploaded in zip(files, uploaded_files):
            Attachmnet.objects.create(
                message=user_msg,
                file=f,
                original_name=f.name,
                mime_type=f.content_type,
                size=f.size,
                gemini_file_ref=uploaded.name
            )

        Messages.objects.create(chat=chat, role="assistant", content=reply_text, interaction_id=interaction.id)

    return JsonResponse({"interaction": reply_text, "chat_id": chat.pk, "title": chat.title})

@require_POST
def delete_chat(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=GUEST_USER)
    # chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
    if request.method == "POST":
        chat.delete()
        return redirect("check")
    else:
        return render(request, "chat/chatpage.html", {"chat": chat})

def build_input(client, text, file_pairs):
    uploaded_files = []
    for fobj, mine in file_pairs:
        uploaded = client.files.upload(file=fobj, config={"mime_type": mine})
        uploaded_files.append(uploaded)
    interaction_input = []
    if text:
        interaction_input.append({"type": "text", "text": text})
    for uploaded in uploaded_files:
        interaction_input.append({"type": "document", "uri": uploaded.uri, "mime_type": uploaded.mime_type})
    return interaction_input, uploaded_files

@require_POST
def edit_message(request, message_id):
    new_text = request.POST.get("message", "").strip()
    if not new_text:
        return JsonResponse({"error": "message cannot be empty"}, status=400)

    user_msg = get_object_or_404(Messages, pk=message_id, role="user", chat__user=GUEST_USER)
    chat = user_msg.chat

    previous = Messages.objects.filter(chat=chat, role="assistant", id__lt=user_msg.id).order_by("-id").first()
    context_id = (previous.interaction_id if previous else None) or None

    client = genai.Client(api_key=os.getenv("API_KEY"))
    try:
        file_pairs = [(a.file.path, a.mime_type) for a in user_msg.attachments.all()]
        interaction_input, _ = build_input(client, new_text, file_pairs)

        interaction = client.interactions.create(
            model="gemini-3.5-flash-lite",
            input=interaction_input,
            previous_interaction_id=context_id,
        )
        reply_text = interaction.output_text
    except Exception:
        traceback.print_exc()
        return JsonResponse({"error": "model failed"}, status=502)

    with transaction.atomic():
        chat = Chat.objects.select_for_update().get(pk=chat.pk)

        if not Messages.objects.filter(pk=user_msg.pk, chat=chat).exists():
            return JsonResponse({"error": "message no longer exists"}, status=409)

        for a in Attachmnet.objects.filter(message__chat=chat, message__id__gt=user_msg.id): 
            a.file.delete(save=False)
        Messages.objects.filter(chat=chat, id__gt=user_msg.id).delete()

        user_msg.content = new_text
        user_msg.save(update_fields=["content"])

        new_msg = Messages.objects.create(
            chat=chat,
            role="assistant",
            content=reply_text,
            interaction_id=interaction.id,
        )
        chat.last_interaction_id = interaction.id
        chat.save(update_fields=["last_interaction_id", "updated_at"])

    return JsonResponse({"user_message_id": user_msg.id, "message_id": new_msg.id, "interaction": reply_text, "interaction_id": interaction.id,})
    

@require_POST
def regenerate(request, message_id):
    m = get_object_or_404(Messages, pk=message_id, role="assistant", chat__user=GUEST_USER)
    chat = m.chat

    user_msg = Messages.objects.filter(chat=chat, role="user", id__lt=m.id).order_by("-id").first()
    if user_msg is None:
        return JsonResponse({"error": "No user message before this message"}, status=400)
    previous = Messages.objects.filter(chat=chat,role="assistant",id__lt=user_msg.id). order_by("-id").first()

    context_id = (previous.interaction_id if previous else None) or None

    client = genai.Client(api_key=os.getenv("API_KEY"))
    try:
        file_pairs = [(a.file.path, a.mime_type) for a in user_msg.attachments.all()]
        interaction_input, _= build_input(client, user_msg.content, file_pairs)

        interaction = client.interactions.create(
            model = "gemini-3.5-flash-lite",
            input = interaction_input,
            previous_interaction_id=context_id
        )
        reply_text = interaction.output_text
    except Exception:
        traceback.print_exc()
        return JsonResponse({"error": "model failed"}, status=502)

    with transaction.atomic():
        chat = Chat.objects.select_for_update().get(pk=chat.pk)

        if not Messages.objects.filter(pk=m.pk, chat=chat).exists():
            return JsonResponse({"error": "messages no longer exists"}, status=409)

        for a in Attachmnet.objects.filter(message__chat=chat, message__id__gte=m.id):
            a.file.delete(save=False)

        Messages.objects.filter(chat=chat, id__gte=m.id).delete()
        new_msg = Messages.objects.create(
            chat=chat,
            role="assistant",
            content=reply_text,
            interaction_id=interaction.id,
        )
        chat.last_interaction_id = interaction.id
        chat.save(update_fields=["last_interaction_id", "updated_at"])

    return JsonResponse({"message_id": new_msg.id, "interaction": reply_text, "interaction_id": interaction.id})









