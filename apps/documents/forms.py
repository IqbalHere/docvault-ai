import mimetypes
from pathlib import Path
from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from apps.accounts.models import Department
from .models import Document

ALLOWED_EXTENSIONS = {'.pdf', '.md'}
ALLOWED_MIME_TYPES = {
    '.pdf': {'application/pdf', 'application/x-pdf'},
    '.md': {
        'text/markdown',
        'text/x-markdown',
        'text/plain',
        'application/octet-stream',
        '',
    },
}


def validate_uploaded_document_payload(uploaded_file) -> tuple[str, str]:
    """
    Validate file size (<= 20MB), extension (.pdf/.md), MIME header, and magic bytes.
    Returns `(normalized_extension, detected_mime_type)`.
    """
    max_bytes = getattr(settings, 'MAX_UPLOAD_SIZE_BYTES', 20 * 1024 * 1024)
    if uploaded_file.size > max_bytes:
        raise ValidationError('File exceeds the maximum allowed payload size of 20 MB.')
    if uploaded_file.size == 0:
        raise ValidationError('Uploaded file cannot be empty.')

    ext = Path(uploaded_file.name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError('Only PDF (.pdf) and Markdown (.md) documents are supported.')

    declared_mime = (getattr(uploaded_file, 'content_type', '') or '').split(';')[0].strip().lower()
    guessed_mime = (mimetypes.guess_type(uploaded_file.name)[0] or '').lower()
    if declared_mime and declared_mime not in ALLOWED_MIME_TYPES[ext]:
        raise ValidationError(f'Invalid MIME type "{declared_mime}" for {ext} upload.')

    # Read magic bytes / header sample safely without consuming the file stream
    pos = uploaded_file.tell() if hasattr(uploaded_file, 'tell') else 0
    header = uploaded_file.read(2048)
    if hasattr(uploaded_file, 'seek'):
        uploaded_file.seek(pos)

    if ext == '.pdf':
        if not header.lstrip().startswith(b'%PDF-'):
            raise ValidationError('Invalid PDF payload: missing %PDF- magic header.')
        detected_mime = 'application/pdf'
    else:
        if b'\x00' in header:
            raise ValidationError('Invalid Markdown payload: binary bytes detected.')
        try:
            header.decode('utf-8', errors='strict')
        except UnicodeDecodeError:
            # Guard against cutting a multi-byte UTF-8 sequence at byte 2048
            try:
                header[:-4].decode('utf-8', errors='strict')
            except UnicodeDecodeError as exc:
                raise ValidationError('Invalid Markdown payload: file must be valid UTF-8 text.') from exc
        detected_mime = declared_mime or guessed_mime or 'text/markdown'

    return ext, detected_mime


class DocumentUploadForm(forms.ModelForm):
    class Meta:
        model = Document
        fields = ['title', 'file', 'allowed_departments']
        widgets = {
            'title': forms.TextInput(
                attrs={
                    'class': 'form-input',
                    'placeholder': 'e.g., Q4 Executive Compensation Policy',
                    'required': True,
                }
            ),
            'file': forms.FileInput(
                attrs={
                    'class': 'form-input',
                    'accept': '.pdf,.md,application/pdf,text/markdown',
                    'required': True,
                }
            ),
            'allowed_departments': forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if self.user and self.user.organization:
            self.fields['allowed_departments'].queryset = self.user.get_uploadable_departments()
        else:
            self.fields['allowed_departments'].queryset = Department.objects.none()
        self.fields['allowed_departments'].required = True

    def clean_file(self):
        uploaded_file = self.cleaned_data.get('file')
        if not uploaded_file:
            raise ValidationError('Please select a PDF or Markdown file.')
        _, detected_mime = validate_uploaded_document_payload(uploaded_file)
        self.detected_mime_type = detected_mime
        return uploaded_file

    def clean_allowed_departments(self):
        depts = self.cleaned_data.get('allowed_departments')
        if not depts or not depts.exists():
            raise ValidationError('Select at least one authorized department.')
        allowed_qs = self.user.get_uploadable_departments() if self.user else Department.objects.none()
        allowed_ids = set(allowed_qs.values_list('id', flat=True))
        for dept in depts:
            if dept.id not in allowed_ids:
                raise ValidationError(f'You are not authorized to tag documents for {dept.name}.')
        return depts
