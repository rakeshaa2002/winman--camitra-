from django.contrib import admin

from .models import Document, DocumentRequest, ValidationResult, ValidationRule

admin.site.register(Document)
admin.site.register(DocumentRequest)


@admin.register(ValidationRule)
class ValidationRuleAdmin(admin.ModelAdmin):
    list_display = ("code", "severity", "message_template", "active")


@admin.register(ValidationResult)
class ValidationResultAdmin(admin.ModelAdmin):
    list_display = ("computation", "rule", "message", "resolved", "acknowledged_by")
    list_filter = ("resolved", "rule__severity")
