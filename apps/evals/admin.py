from django.contrib import admin
from .models import EvalRun, QueryLog


@admin.register(QueryLog)
class QueryLogAdmin(admin.ModelAdmin):
    list_display = ('short_question', 'user', 'organization', 'latency_ms', 'tokens_used', 'feedback', 'created_at')
    list_filter = ('feedback', 'organization', 'created_at')
    search_fields = ('question', 'answer', 'user__username')
    readonly_fields = ('id', 'created_at')

    @admin.display(description='Question')
    def short_question(self, obj):
        return (obj.question or '')[:70]


@admin.register(EvalRun)
class EvalRunAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'total_queries', 'recall_at_5', 'rbac_pass_rate', 'avg_latency_ms')
    readonly_fields = ('id', 'created_at')
