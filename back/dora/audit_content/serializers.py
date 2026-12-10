from rest_framework import serializers

from . import checks, review
from .models import Anomaly


class DecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[(decision.value, decision.label) for decision in review.USER_DECISIONS]
    )


class EnumSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class ReviewedServiceSerializer(serializers.Serializer):
    slug = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    structure_name = serializers.CharField(source="structure.name")
    categories = serializers.SerializerMethodField()
    subcategories = serializers.SerializerMethodField()

    def get_categories(self, service):
        return EnumSerializer(service.categories.order_by("value"), many=True).data

    def get_subcategories(self, service):
        return EnumSerializer(service.subcategories.order_by("value"), many=True).data


class AnomalyReviewSerializer(serializers.ModelSerializer):
    """Ce que la page de revue affiche d'une anomalie.

    Le contrôle qui a relevé l'anomalie dit ce sur quoi elle porte (`describe`) ;
    le service est rendu dans son état actuel, même s'il a changé depuis l'audit.
    """

    check = serializers.CharField(source="check_name")
    label = serializers.SerializerMethodField()
    highlighted_categories = serializers.SerializerMethodField()
    highlighted_subcategories = serializers.SerializerMethodField()
    service = ReviewedServiceSerializer()

    class Meta:
        model = Anomaly
        fields = [
            "id",
            "check",
            "key",
            "label",
            "highlighted_categories",
            "highlighted_subcategories",
            "resolution",
            "service",
        ]
        read_only_fields = fields

    def _description(self, anomaly):
        if not hasattr(self, "_cached_description"):
            self._cached_description = checks.find(anomaly.check_name).describe(anomaly)
        return self._cached_description

    def get_label(self, anomaly):
        return self._description(anomaly).label

    def get_highlighted_categories(self, anomaly):
        return self._description(anomaly).categories

    def get_highlighted_subcategories(self, anomaly):
        return self._description(anomaly).subcategories
