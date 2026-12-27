from django.contrib import admin
from .models import DocumentChunk


@admin.register(DocumentChunk)
class DocumentChunkAdmin(admin.ModelAdmin):
    list_display = ('document', 'page_number', 'chunk_index', 'created_at')
    list_filter = ('document__organization', 'document')
    search_fields = ('content', 'document__title')
    readonly_fields = ('id', 'created_at')
