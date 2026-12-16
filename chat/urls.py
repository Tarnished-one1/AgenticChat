from django.urls import path
from chat import views

urlpatterns = [
    path('', views.check, name="check"),
    path('chat/', views.chat, name="chat"),
    path('chat/<int:chat_id>/messages/', views.chat_messages, name="chat_messages"),
    path('chat/<int:chat_id>/delete/', views.delete_chat, name="delete_chat"),
]