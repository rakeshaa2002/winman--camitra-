from django.contrib import admin

from .models import Computation, ComputationRow, ImportedFigure, ScheduleData, SheetNode, StatusHead


@admin.register(SheetNode)
class SheetNodeAdmin(admin.ModelAdmin):
    list_display = ("ay", "key", "label", "node_type", "value_col", "status_visibility", "regime_visibility", "visibility_predicate",
                    "import_authority", "rule_section", "formula")
    list_filter = ("ay", "node_type", "regime_visibility", "import_authority")
    search_fields = ("key", "label", "formula")


@admin.register(StatusHead)
class StatusHeadAdmin(admin.ModelAdmin):
    list_display = ("ay", "status", "head", "available", "reason")
    list_filter = ("ay", "available", "status", "head")


@admin.register(Computation)
class ComputationAdmin(admin.ModelAdmin):
    list_display = ("client", "ay", "assessee_status", "filing_section", "status", "filing_regime", "prepared_by", "approved_by")
    list_filter = ("ay", "assessee_status", "filing_section", "status", "filing_regime")


admin.site.register(ComputationRow)
admin.site.register(ScheduleData)
admin.site.register(ImportedFigure)
