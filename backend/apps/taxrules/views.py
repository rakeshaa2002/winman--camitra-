from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.core.views import ay_param

from .models import HeadRule, SectionRef, TaxYear, TaxYearParam
from .serializers import HeadRuleSerializer, SectionRefSerializer, TaxYearParamSerializer, TaxYearSerializer


@api_view(["GET"])
def rules(request):
    """Read-only view of the rule tables for an AY (changes go through the admin, by the Law Desk)."""
    ay = ay_param(request)
    return Response({
        "ay": ay,
        "slabs": TaxYearSerializer(TaxYear.objects.filter(ay=ay), many=True).data,
        "params": TaxYearParamSerializer(TaxYearParam.objects.filter(ay=ay), many=True).data,
        "head_rules": HeadRuleSerializer(HeadRule.objects.filter(ay=ay), many=True).data,
        "section_refs": SectionRefSerializer(SectionRef.objects.filter(ay=ay), many=True).data,
    })
