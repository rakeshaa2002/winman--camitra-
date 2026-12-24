from django.contrib import admin

from .models import HeadRule, SectionRef, TaxYear, TaxYearParam


@admin.register(TaxYear)
class TaxYearAdmin(admin.ModelAdmin):
    list_display = ("ay", "status", "regime", "age_band", "slab_from", "slab_to", "rate")
    list_filter = ("ay", "status", "regime", "age_band")


@admin.register(TaxYearParam)
class TaxYearParamAdmin(admin.ModelAdmin):
    list_display = ("ay", "status", "regime", "key", "value", "value_text", "law_reference")
    list_filter = ("ay", "status", "regime")
    search_fields = ("key", "description")


@admin.register(HeadRule)
class HeadRuleAdmin(admin.ModelAdmin):
    list_display = ("ay", "status", "regime", "section", "allowed", "cap_formula")
    list_filter = ("ay", "status", "regime", "allowed")
    search_fields = ("section", "description")


@admin.register(SectionRef)
class SectionRefAdmin(admin.ModelAdmin):
    list_display = ("ay", "logical_key", "display_label")
