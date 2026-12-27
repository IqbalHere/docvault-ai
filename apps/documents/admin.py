from django.contrib import admin
from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('title', 'organization', 'status', 'page_count', 'chunk_count', 'uploaded_by', 'created_at')
    list_filter = ('status', 'organization', 'allowed_departments')
    search_fields = ('title', 'original_filename', 'error_message')
    readonly_fields = ('id', 'created_at', 'updated_at')
