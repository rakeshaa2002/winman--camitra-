from rest_framework import serializers

from .models import HeadRule, SectionRef, TaxYear, TaxYearParam


class TaxYearSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxYear
        fields = ["id", "ay", "status", "regime", "age_band", "slab_from", "slab_to", "rate"]


class TaxYearParamSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxYearParam
        fields = ["id", "ay", "status", "regime", "key", "value", "value_text", "description", "law_reference"]


class HeadRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = HeadRule
        fields = ["id", "ay", "status", "regime", "section", "allowed", "cap_formula", "description"]


class SectionRefSerializer(serializers.ModelSerializer):
    class Meta:
        model = SectionRef
        fields = ["id", "ay", "logical_key", "display_label"]
