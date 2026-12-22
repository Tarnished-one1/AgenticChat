from django.views.decorators.http import require_POST, require_GET
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from google import genai
from .models import Chat, Messages, Attachmnet
from django.db import transaction
import os
import io
import traceback
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import login
from functools import wraps
from django.conf import settings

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

def mime_for(f):
    return ALLOWED_TYPES.get(os.path.splitext(f.name)[1].lower())

MODEL_NAME = "gemma-4-31b-it"
MAX_FILES = 5
MAX_FILE_SIZE = 20 * 1024 * 1024
TOOLS=[{'type': 'google_search'}]

def search_requested(request):
    return settings.SEARCH_ENABLED and request.POST.get("search") == "on"

def tool_args(use_search):
    return {"tools": TOOLS} if use_search else{}

def api_login_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "login required"}, status=401)
        return view(request, *args, **kwargs)
    return wrapper

def signup(request):
    if request.method == 'POST':
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            return redirect('check')
    else:
        form = UserCreationForm()
    return render(request, "registration/register.html", {"form": form})

@login_required
def current_user(request):
    return request.user

def get_client():
    secret_key = os.getenv("API_KEY")
    client = genai.Client(api_key=secret_key)
    return client

class ModelError(Exception):
    pass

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

def call_model(user_msg, text, context_id, use_search=False):
    client = get_client()
    file_pairs = [(a.file.path, a.mime_type) for a in user_msg.attachments.all()]

    try:
        interaction_input, _ = build_input(client, text, file_pairs)
        
        interaction = client.interactions.create(
            model=MODEL_NAME,
            input=interaction_input,
            previous_interaction_id=context_id,
            **tool_args(use_search),
        )

        return interaction
    except Exception:
        traceback.print_exc()
        raise ModelError

class MessageGone(Exception):
    pass

def save_rerun(user_msg, new_text, reply_text, interaction_id):
    with transaction.atomic():
        chat = Chat.objects.select_for_update().get(pk=user_msg.chat_id)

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
            interaction_id=interaction_id,
        )
        chat.last_interaction_id = interaction_id
        chat.save(update_fields=["last_interaction_id", "updated_at"])

        return new_msg

@login_required
def check(request):
    chats = Chat.objects.filter(user=current_user(request))
    return render(request, "chat/chatpage.html", {"chats": chats, "search_available":settings.SEARCH_ENABLED})

def get_context_id(chat, user_msg):
    previous = Messages.objects.filter(chat=chat, role="assistant", id__lt=user_msg.id).order_by("-id").first()
    if previous:
        return previous.interaction_id
    return None

@api_login_required
@require_GET
def chat_messages(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=current_user(request))
    msgs = Messages.objects.filter(chat=chat).order_by("id").prefetch_related("attachments")
    data = [{"id": m.id, "role": m.role, "content": m.content, "attachments": [{
        "name": a.original_name, "url": a.file.url, "mime_type": a.mime_type
        } for a in m.attachments.all()],
        } for m in msgs]
    return JsonResponse({"messages": data})

@api_login_required
@require_POST
def chat(request):
    use_search = search_requested(request)
    user = current_user(request)
    client = get_client()
    user_message = request.POST.get("message", "").strip()
    files = request.FILES.getlist("files")

    if len(files) > MAX_FILES:
        return JsonResponse({"error": f"too many files (max {MAX_FILES} are allowed)"}, status=400)

    for f in files:
        if f.size > MAX_FILE_SIZE:
            return JsonResponse({"error": f"{f.name} exeeds the {MAX_FILE_SIZE // (1024 * 1024)} file size limite"}, status=400)

        if mime_for(f) is None:
            return JsonResponse({"error": f"{f.name}: unsupported file type {mime_for(f)}"}, status=400)

    if not user_message and not files:
        return JsonResponse({"error": f"send text or at least one flle"}, status=400)

    chat_id = request.POST.get("chat_id")

    if chat_id:
        chat = get_object_or_404(Chat, pk=chat_id, user=user)
    else:
        title = user_message[:100] or files[0].name
        chat = Chat(user=user, title=title)

    uploaded_files = []
    try:
        for f in files:
            data = io.BytesIO(f.read())
            uploaded = client.files.upload(
                file = data,
                config = {"mime_type": mime_for(f)},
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
            model = MODEL_NAME,
            input = interaction_input,
            previous_interaction_id=chat.last_interaction_id or None,
            **tool_args(use_search),
        )

        reply_text = interaction.output_text
    except Exception:
        traceback.print_exc()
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
                mime_type=mime_for(f),
                size=f.size,
                gemini_file_ref=uploaded.name
            )

        Messages.objects.create(chat=chat, role="assistant", content=reply_text, interaction_id=interaction.id)

    return JsonResponse({"interaction": reply_text, "chat_id": chat.pk, "title": chat.title})

@login_required
@require_POST
def delete_chat(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=current_user(request))
    if request.method == "POST":
        chat.delete()
        return redirect("check")
    else:
        return render(request, "chat/chatpage.html", {"chat": chat})

@api_login_required
@require_POST
def edit_message(request, message_id):
    new_text = request.POST.get("message", "").strip()
    if not new_text:
        return JsonResponse({"error": "message cannot be empty"}, status=400)

    user_msg = get_object_or_404(Messages, pk=message_id, role="user", chat__user=current_user(request))
    chat = user_msg.chat

    context_id = get_context_id(chat, user_msg)

    try:
        interaction = call_model(user_msg, new_text, context_id, use_search=False)
    except ModelError:
        return JsonResponse({"error": "Model failed"}, status=502)
    reply_text = interaction.output_text

    try:
        new_msg = save_rerun(user_msg, new_text, reply_text, interaction.id)
    except MessageGone:
        return JsonResponse({"error": "message no longer exists"}, status=409)

    return JsonResponse({"user_message_id": user_msg.id, "message_id": new_msg.id, "interaction": reply_text, "interaction_id": interaction.id,})
    
@api_login_required
@require_POST
def regenerate(request, message_id):
    m = get_object_or_404(Messages, pk=message_id, role="assistant", chat__user=current_user(request))
    chat = m.chat

    user_msg = Messages.objects.filter(chat=chat, role="user", id__lt=m.id).order_by("-id").first()
    if user_msg is None:
        return JsonResponse({"error": "No user message before this message"}, status=400)

    context_id = get_context_id(chat, user_msg)

    try:
        interaction = call_model(user_msg, user_msg.content, context_id, use_search=False)
    except ModelError:
        return JsonResponse({"error": "Model failed"}, status=502)
    reply_text = interaction.output_text

    try:
        new_msg = save_rerun(user_msg, user_msg.content, reply_text, interaction.id)
    except MessageGone:
        return JsonResponse({"error": "message no longer exists"}, status=409)

    return JsonResponse({"message_id": new_msg.id, "interaction": reply_text, "interaction_id": interaction.id})









