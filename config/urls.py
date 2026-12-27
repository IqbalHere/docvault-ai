from django.contrib import admin
from django.urls import include, path
from apps.documents.api_views import DocumentDetailAPIView, DocumentListCreateAPIView
from apps.rag.api_views import RagQueryAPIView, health_check

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('apps.accounts.urls')),
    path('documents/', include('apps.documents.urls')),
    path('', include('apps.rag.urls')),
    path('', include('apps.evals.urls')),
    # DRF Programmatic REST API (FR-6 & Section 7)
    path('api/health/', health_check, name='api_health'),
    path('api/v1/query/', RagQueryAPIView.as_view(), name='api_query'),
    path('api/v1/documents/', DocumentListCreateAPIView.as_view(), name='api_documents'),
    path('api/v1/documents/<uuid:pk>/', DocumentDetailAPIView.as_view(), name='api_document_detail'),
]
