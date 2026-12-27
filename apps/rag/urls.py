from django.urls import path
from . import views

urlpatterns = [
    path('chat/', views.chat_workspace, name='chat_workspace'),
    path('chat/stream/', views.chat_stream, name='chat_stream'),
    path('chat/chunks/<uuid:chunk_id>/', views.chunk_detail, name='chunk_detail'),
]
