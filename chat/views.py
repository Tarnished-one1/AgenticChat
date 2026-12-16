from django.views.decorators.http import require_POST, require_GET
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from google import genai
from .models import Chat, Messages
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
    data = [{"role": m.role, "content": m.content} for m in msgs]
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

    interaction = client.interactions.create(
        model = "gemini-3.5-flash-lite",
        input = user_message,
        previous_interaction_id=chat.last_interaction_id or None
    )

    reply_text = interaction.output_text

    chat.last_interaction_id = interaction.id
    chat.save()

    Messages.objects.create(chat=chat, role="user", content=user_message)
    Messages.objects.create(chat=chat, role="assistant", content=reply_text)

    return JsonResponse({"interaction": reply_text, "chat_id": chat.pk, "title": chat.title})

def delete_chat(request, chat_id):
    chat = get_object_or_404(Chat, pk=chat_id, user=GUEST_USER)
    # chat = get_object_or_404(Chat, pk=chat_id, user=request.user)
    if request.method == "POST":
        chat.delete()
        return redirect("check")
    else:
        return render(request, "chat/chat_page.html", {"chat": chat})
