"""Revue d'une anomalie par la structure : consultation, puis décision.

Aucune de ces fonctions ne modifie le service : la réponse est seulement
enregistrée sur l'anomalie.
"""

from django.utils import timezone

from .models import Anomaly

# Décisions qu'une structure peut prendre ; `dismissed` est réservée à l'équipe.
USER_DECISIONS = [Anomaly.Resolution.REMOVAL_CONFIRMED, Anomaly.Resolution.KEPT]


def mark_viewed(anomaly: Anomaly, user) -> bool:
    """Enregistre la première consultation de l'anomalie.

    Les suivantes, par la même personne ou par une autre, ne sont pas conservées.
    Rend vrai si c'était la première.
    """
    updated = Anomaly.objects.filter(pk=anomaly.pk, viewed_at__isnull=True).update(
        viewed_at=timezone.now(), viewed_by=user
    )
    anomaly.refresh_from_db(fields=["viewed_at", "viewed_by"])
    return bool(updated)


def resolve(anomaly: Anomaly, user, decision: str) -> bool:
    """Enregistre la décision de la structure sur une anomalie.

    Une décision ne se remplace pas : sur une anomalie déjà résolue, rien ne change.
    Rend vrai si la décision a été enregistrée.
    """
    if decision not in USER_DECISIONS:
        raise ValueError(f"Décision inconnue : {decision}")

    updated = Anomaly.objects.filter(pk=anomaly.pk, resolution__isnull=True).update(
        resolution=decision, resolved_at=timezone.now(), resolved_by=user
    )
    anomaly.refresh_from_db(fields=["resolution", "resolved_at", "resolved_by"])
    return bool(updated)
