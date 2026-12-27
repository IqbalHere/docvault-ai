from rest_framework import serializers
from apps.accounts.models import Department
from .forms import validate_uploaded_document_payload
from .models import Document


class DocumentSerializer(serializers.ModelSerializer):
    allowed_departments = serializers.SlugRelatedField(
        many=True,
        read_only=True,
        slug_field='name',
    )
    organization_name = serializers.CharField(source='organization.name', read_only=True)

    class Meta:
        model = Document
        fields = [
            'id',
            'title',
            'original_filename',
            'organization_name',
            'allowed_departments',
            'status',
            'error_message',
            'file_size',
            'mime_type',
            'page_count',
            'chunk_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class DocumentUploadSerializer(serializers.ModelSerializer):
    allowed_department_ids = serializers.PrimaryKeyRelatedField(
        source='allowed_departments',
        many=True,
        queryset=Department.objects.all(),
        write_only=True,
    )

    class Meta:
        model = Document
        fields = ['id', 'title', 'file', 'allowed_department_ids', 'status', 'created_at']
        read_only_fields = ['id', 'status', 'created_at']

    def validate_file(self, value):
        _, mime = validate_uploaded_document_payload(value)
        self._detected_mime = mime
        return value

    def validate_allowed_departments(self, departments):
        request = self.context['request']
        user = request.user
        if not user.can_upload_documents:
            raise serializers.ValidationError('Your role does not permit uploading documents.')
        if not departments:
            raise serializers.ValidationError('At least one department must be selected.')
        allowed_ids = set(user.get_uploadable_departments().values_list('id', flat=True))
        for dept in departments:
            if dept.id not in allowed_ids:
                raise serializers.ValidationError(
                    f'Not authorized to assign department "{dept.name}".'
                )
        return departments

    def create(self, validated_data):
        request = self.context['request']
        departments = validated_data.pop('allowed_departments')
        uploaded_file = validated_data['file']
        doc = Document.objects.create(
            organization=request.user.organization,
            uploaded_by=request.user,
            original_filename=uploaded_file.name,
            file_size=uploaded_file.size,
            mime_type=getattr(self, '_detected_mime', ''),
            status=Document.STATUS_PENDING,
            **validated_data,
        )
        doc.allowed_departments.set(departments)
        return doc
