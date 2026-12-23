from django.urls import path
from chat import views

urlpatterns = [
    path('', views.check, name="check"),
    path('signup/', views.signup, name='signup'),
    path('chat/', views.chat, name="chat"),
    path('chat/<int:chat_id>/messages/', views.chat_messages, name="chat_messages"),
    path('chat/<int:chat_id>/delete/', views.delete_chat, name="delete_chat"),
    path('message/<int:message_id>/regenerate/', views.regenerate, name="regenerate_msg"),
    path('message/<int:message_id>/edit/', views.edit_message, name="edit_msg"),
    path('attachment/<int:attachment_id>/', views.download_attachment, name="attachment"),
]