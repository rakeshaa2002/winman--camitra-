from rest_framework import serializers

from apps.taxrules.models import REGIMES, TaxYear

from .models import AuditLog, Client, Firm, User
from .reading import law
from .services import client_age_band


class FirmSerializer(serializers.ModelSerializer):
    class Meta:
        model = Firm
        fields = ["id", "name", "pan", "address", "contact_email", "contact_phone"]


class UserSerializer(serializers.ModelSerializer):
    firm = FirmSerializer(read_only=True)
    can_approve = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "role", "can_approve", "firm"]


class ClientSerializer(serializers.ModelSerializer):
    aadhaar = serializers.CharField(write_only=True, required=False, allow_blank=True)
    age_band = serializers.SerializerMethodField()
    status_label = serializers.CharField(source="get_assessee_status_display", read_only=True)
    regimes = serializers.SerializerMethodField()

    class Meta:
        model = Client
        fields = [
            "id", "name", "pan", "assessee_status", "status_label", "date_of_birth", "aadhaar", "aadhaar_masked",
            "residential_status", "address", "email", "mobile", "bank_ifsc", "bank_account",
            "age_band", "regimes", "created_at", "updated_at",
        ]
        read_only_fields = ["aadhaar_masked", "created_at", "updated_at"]

    def _ay(self):
        return self.context.get("ay") or "2026-27"

    def get_age_band(self, obj):
        return client_age_band(obj, self._ay())

    def get_regimes(self, obj):
        """What the client may file under, from the rate table; the first is the default."""
        found = self.context.setdefault("regimes", {})
        if obj.assessee_status not in found:
            rated = {regime for status, regime in law(("rated", self._ay()), lambda: set(TaxYear.objects.filter(ay=self._ay()).order_by().values_list("status", "regime").distinct())) if status == obj.assessee_status}
            found[obj.assessee_status] = [{"code": code, "label": label} for code, label in REGIMES if code in rated]
        return found[obj.assessee_status]


class AuditLogSerializer(serializers.ModelSerializer):
    user = serializers.CharField(source="user.username", default=None)

    class Meta:
        model = AuditLog
        fields = ["id", "model", "record_id", "field", "old_value", "new_value", "action", "note", "user", "timestamp"]
