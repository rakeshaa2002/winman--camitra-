from django.contrib import admin

from .models import AisEntry, Form26ASEntry, StagedImport, StagedItem


class StagedItemInline(admin.TabularInline):
    model = StagedItem
    extra = 0
    fields = ("key", "label", "value", "confidence", "method", "accepted", "corrected", "dropped")
    readonly_fields = ("key", "label", "confidence", "method")


@admin.register(StagedImport)
class StagedImportAdmin(admin.ModelAdmin):
    list_display = ("original_name", "kind", "client", "ay", "status", "employee_pan", "tan", "created_at")
    list_filter = ("kind", "status", "ay")
    inlines = [StagedItemInline]


@admin.register(Form26ASEntry)
class Form26ASEntryAdmin(admin.ModelAdmin):
    list_display = ("client", "ay", "tan", "deductor_name", "section", "tds_deducted", "source")


@admin.register(AisEntry)
class AisEntryAdmin(admin.ModelAdmin):
    list_display = ("client", "ay", "code", "category", "source", "amount")
