"""Only the tables of the law and of the ways to the portal. Logins, their log and sessions have no page here on purpose."""
from django.contrib import admin

from .models import GstCellRule, GstDueDate, GstFormRule, GstFormTransport, GstListItem, GstRateParam, GstState, GstTransport


@admin.register(GstRateParam)
class GstRateParamAdmin(admin.ModelAdmin):
    list_display = ("parameter", "option", "valid_from", "valid_to", "value", "unit", "law_reference")
    list_filter = ("parameter",)
    search_fields = ("parameter", "description")


@admin.register(GstState)
class GstStateAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "valid_from", "valid_to", "due_group", "registers")


@admin.register(GstListItem)
class GstListItemAdmin(admin.ModelAdmin):
    list_display = ("list_code", "sort_order", "label", "portal_code", "valid_from", "valid_to", "source")
    list_filter = ("list_code", "source")
    search_fields = ("label", "portal_code", "note")


@admin.register(GstFormRule)
class GstFormRuleAdmin(admin.ModelAdmin):
    list_display = ("form", "kind", "tax_payer_type", "scheme", "period_type", "month_in_quarter", "due_group", "due_months_after", "due_day", "valid_from", "valid_to")
    list_filter = ("tax_payer_type", "scheme", "form")


@admin.register(GstDueDate)
class GstDueDateAdmin(admin.ModelAdmin):
    list_display = ("form", "period_start", "period_end", "state_code", "due_date", "notification")
    list_filter = ("form",)


@admin.register(GstCellRule)
class GstCellRuleAdmin(admin.ModelAdmin):
    list_display = ("form", "cells", "valid_from", "valid_to", "reason")


@admin.register(GstTransport)
class GstTransportAdmin(admin.ModelAdmin):
    list_display = ("code", "rank", "note")


@admin.register(GstFormTransport)
class GstFormTransportAdmin(admin.ModelAdmin):
    list_display = ("form", "transport", "supported", "note")
    list_filter = ("transport", "supported")
