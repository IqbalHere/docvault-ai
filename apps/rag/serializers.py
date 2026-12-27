from rest_framework import serializers


class RagQueryRequestSerializer(serializers.Serializer):
    question = serializers.CharField(max_length=2000, trim_whitespace=True)
    limit = serializers.IntegerField(min_value=1, max_value=10, default=5, required=False)


class CitationSerializer(serializers.Serializer):
    chunk_id = serializers.UUIDField()
    document_id = serializers.UUIDField()
    document_title = serializers.CharField()
    page_number = serializers.IntegerField()
    chunk_index = serializers.IntegerField()
    content = serializers.CharField()
    departments = serializers.ListField(child=serializers.CharField())
    rrf_score = serializers.FloatField()
    dense_rank = serializers.IntegerField(allow_null=True)
    dense_score = serializers.FloatField(allow_null=True)
    sparse_rank = serializers.IntegerField(allow_null=True)
    sparse_score = serializers.FloatField(allow_null=True)
