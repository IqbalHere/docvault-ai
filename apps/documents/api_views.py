from django.db import transaction
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .models import Document
from .serializers import DocumentSerializer, DocumentUploadSerializer
from .tasks import process_document_task
from .views import _get_visible_documents_queryset


class DocumentListCreateAPIView(generics.ListCreateAPIView):
    """DRF endpoint for listing RBAC-scoped documents and queuing async ingestion."""

    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return _get_visible_documents_queryset(self.request.user)

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return DocumentUploadSerializer
        return DocumentSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        doc = serializer.save()
        transaction.on_commit(lambda: process_document_task.delay(str(doc.id)))
        out = DocumentSerializer(doc, context={'request': request})
        return Response(out.data, status=status.HTTP_202_ACCEPTED)


class DocumentDetailAPIView(generics.RetrieveAPIView):
    """DRF endpoint for inspecting a single document's indexing status and metadata."""

    permission_classes = [IsAuthenticated]
    serializer_class = DocumentSerializer

    def get_queryset(self):
        return _get_visible_documents_queryset(self.request.user)
