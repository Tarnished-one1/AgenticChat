from django.views.decorators.http import require_POST, require_GET
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from google import genai
from .models import Chat, Messages
from django.db import transaction
import os

GUEST_USER = "guest"

def check(request):
    chats = Chat.objects.filter(user=GUEST_USER)
    # chats = Chat.objects.filter(user=request.user)
    return render(request, "chat/chatpage.html", {"chats": chats})

@require_GET
def chat_messages(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=GUEST_USER)
    # chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
    msgs = Messages.objects.filter(chat=chat).order_by("id")
    data = [{"id": m.id, "role": m.role, "content": m.content} for m in msgs]
    return JsonResponse({"messages": data})

@require_POST
def chat(request):
    secret_key = os.getenv("API_KEY")
    client = genai.Client(api_key=secret_key)
    user_message = request.POST.get("message", "").strip()

    chat_id = request.POST.get("chat_id")

    if chat_id:
        # chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
        chat = get_object_or_404(Chat, pk=chat_id, user=GUEST_USER)
    else:
        # chat = Chat(user=request.user, title=user_message[:100])
        chat = Chat(user=GUEST_USER, title=user_message[:100])

    try:
        interaction = client.interactions.create(
            model = "gemini-3.5-flash-lite",
            input = user_message,
            previous_interaction_id=chat.last_interaction_id or None
        )

        reply_text = interaction.output_text
    except Exception:
        return JsonResponse({"error": "Model call failed"}, status=502)

    with transaction.atomic():
        chat.last_interaction_id = interaction.id
        chat.save()

        Messages.objects.create(chat=chat, role="user", content=user_message)
        Messages.objects.create(chat=chat, role="assistant", content=reply_text, interaction_id=interaction.id)

    return JsonResponse({"interaction": reply_text, "chat_id": chat.pk, "title": chat.title})

def delete_chat(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=GUEST_USER)
    # chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
    if request.method == "POST":
        chat.delete()
        return redirect("check")
    else:
        return render(request, "chat/chat_page.html", {"chat": chat})

@require_POST
def regenerate(request, message_id):
    m = get_object_or_404(Messages, pk=message_id, role="assistant", chat__user=GUEST_USER)
    chat = m.chat

    user_msg = Messages.objects.filter(chat=chat, role="user", id__lt=m.id).order_by("-id").first()
    if user_msg is None:
        return JsonResponse({"error": "No user message before this message"}, status=400)
    previous = Messages.objects.filter(chat=chat,role="assistant",id__lt=user_msg.id). order_by("-id").first()

    context_id = previous.interaction_id if previous else None

    client = genai.Client(api_key=os.getenv("API_KEY"))
    try:
        interaction = client.interactions.create(
            model = "gemini-3.5-flash-lite",
            input = user_msg.content,
            previous_interaction_id=context_id
        )
        reply_text = interaction.output_text
    except Exception:
        return JsonResponse({"error": "model failed"}, status=502)

    with transaction.atomic():
        chat = Chat.objects.select_for_update().get(pk=chat.pk)

        if not Messages.objects.filter(pk=m.pk, chat=chat).exists():
            return JsonResponse({"error": "messages no longer exists"}, status=409)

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









