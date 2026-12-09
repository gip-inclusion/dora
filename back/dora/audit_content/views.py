from rest_framework import exceptions, permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from . import checks, review
from .models import Anomaly
from .serializers import AnomalyReviewSerializer, DecisionSerializer


@api_view(["GET", "POST"])
@permission_classes([permissions.IsAuthenticated])
def anomaly_review(request, anomaly_id: int):
    """Revue d'une anomalie par un membre de la structure.

    `GET` rend l'anomalie et enregistre sa première consultation, sauf par un
    membre de l'équipe DORA ; `POST` enregistre la décision (`removal_confirmed`
    ou `kept`). Ni l'un ni l'autre ne modifie le service.

    L'anomalie n'existe que pour qui peut modifier le service.
    """
    anomaly = (
        Anomaly.objects.select_related("service__structure")
        .filter(pk=anomaly_id)
        .first()
    )
    if (
        anomaly is None
        or not anomaly.service.can_write(request.user)
        # anomalie d'un contrôle qui n'existe plus : rien à en dire
        or checks.find(anomaly.check_name) is None
    ):
        raise exceptions.NotFound

    if request.method == "POST":
        serializer = DecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # sans effet sur une anomalie déjà résolue, dont on rend alors l'issue
        review.resolve(anomaly, request.user, serializer.validated_data["decision"])
    elif not request.user.is_staff:
        # L'équipe qui vérifie une campagne n'est pas une consultation : elle
        # fausserait le suivi et prendrait la place de la première ouverture
        # par la structure, la seule qui soit conservée.
        review.mark_viewed(anomaly, request.user)

    return Response(AnomalyReviewSerializer(anomaly).data)
