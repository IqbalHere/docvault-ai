from django.urls import path
from . import views

urlpatterns = [
    path('', views.document_list, name='document_list'),
    path('status/', views.document_status_partial, name='document_status_partial'),
    path('<uuid:doc_id>/retry/', views.retry_document, name='retry_document'),
    path('<uuid:doc_id>/delete/', views.delete_document, name='delete_document'),
]
