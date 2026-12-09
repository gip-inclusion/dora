"""Magasin d'anomalies : seul lien entre les commandes `audit` et `notify_structures`.

La première y écrit les anomalies en attente, la seconde les lit.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from dora.structures.models import Structure

from .checks.base import CheckResult
from .models import Anomaly

# Nombre de services traités par requête lors d'un rafraîchissement.
_CHUNK_SIZE = 2000


@dataclass
class RefreshOutcome:
    created: int = 0
    confirmed: int = 0
    deleted: int = 0


@transaction.atomic
def refresh(
    check_name: str, result: CheckResult, *, now: datetime | None = None
) -> RefreshOutcome:
    """Enregistre le résultat d'un contrôle dans la table des anomalies.

    Appelée après chaque lancement réel d'un contrôle. Elle compare ce que le
    contrôle vient de relever à ce qui est déjà enregistré pour lui :

    - anomalie relevée, pas encore enregistrée : elle est créée ;
    - anomalie relevée, déjà enregistrée et en attente : sa date de dernière
      détection (`last_seen_at`) et ses détails sont mis à jour ;
    - anomalie en attente que le contrôle ne relève plus : elle est supprimée,
      le service a été corrigé avant tout signalement ;
    - anomalie déjà signalée ou résolue : elle n'est jamais modifiée, ni recréée
      si le contrôle la relève encore. Une structure n'est donc pas notifiée deux
      fois, et sa décision n'est pas remise en cause.

    Seuls les services de `result.assessed` sont concernés : si le contrôle n'a
    pas pu évaluer un service, ses anomalies restent telles quelles.

    Rend le nombre d'anomalies créées, confirmées et supprimées.
    """
    now = now or timezone.now()
    outcome = RefreshOutcome()

    assessed = {service.id for service in result.assessed}
    assessed_ids = list(assessed)
    detected = {
        (anomaly.service_id, anomaly.key): anomaly
        for anomaly in result.anomalies
        if anomaly.service_id in assessed
    }

    known = set()
    for start in range(0, len(assessed_ids), _CHUNK_SIZE):
        confirmed, obsolete_ids = [], []
        existing = Anomaly.objects.filter(
            check_name=check_name,
            service_id__in=assessed_ids[start : start + _CHUNK_SIZE],
        )
        for anomaly in existing:
            identity = (anomaly.service_id, anomaly.key)
            known.add(identity)
            if not anomaly.is_pending:
                continue
            if identity in detected:
                anomaly.last_seen_at = now
                anomaly.details = detected[identity].details
                confirmed.append(anomaly)
            else:
                obsolete_ids.append(anomaly.pk)

        Anomaly.objects.bulk_update(confirmed, ["last_seen_at", "details"])
        Anomaly.objects.filter(pk__in=obsolete_ids).delete()
        outcome.confirmed += len(confirmed)
        outcome.deleted += len(obsolete_ids)

    created = Anomaly.objects.bulk_create(
        [
            Anomaly(
                check_name=check_name,
                service_id=anomaly.service_id,
                key=anomaly.key,
                details=anomaly.details,
                detected_at=now,
                last_seen_at=now,
            )
            for identity, anomaly in detected.items()
            if identity not in known
        ],
        batch_size=_CHUNK_SIZE,
    )
    outcome.created = len(created)
    return outcome


@dataclass
class StructureAnomalies:
    structure: Structure
    # du plus ancien au plus récent
    anomalies: list[Anomaly] = field(default_factory=list)


def pending_by_structure(
    check_name: str,
    *,
    structure: Structure | None = None,
) -> list[StructureAnomalies]:
    """Anomalies en attente d'un contrôle, regroupées par structure.

    Les structures sont rendues par anomalie en attente la plus ancienne, puis
    par identifiant.
    """
    pending = (
        Anomaly.objects.pending()
        .filter(check_name=check_name)
        .select_related("service__structure")
        # lus par l'e-mail de chaque anomalie : une requête pour toutes
        .prefetch_related("service__subcategories")
        .order_by("detected_at", "id")
    )
    if structure is not None:
        pending = pending.filter(service__structure=structure)

    groups: dict = {}
    for anomaly in pending:
        group = groups.setdefault(
            anomaly.service.structure_id,
            StructureAnomalies(structure=anomaly.service.structure),
        )
        group.anomalies.append(anomaly)

    return sorted(
        groups.values(),
        key=lambda group: (group.anomalies[0].detected_at, group.structure.id),
    )


def mark_reported(
    anomalies: Iterable[Anomaly],
    *,
    recipient_ids: list[int],
    now: datetime | None = None,
) -> None:
    """Enregistre que ces anomalies ont été signalées à ces utilisateurs.

    Seuls leurs identifiants sont conservés : une adresse copiée ici survivrait
    à la suppression ou à l'anonymisation du compte.
    """
    Anomaly.objects.filter(pk__in=[anomaly.pk for anomaly in anomalies]).update(
        reported_at=now or timezone.now(), recipients=recipient_ids
    )


def pending_summary(check_name: str) -> tuple[int, int]:
    """Nombre d'anomalies en attente d'un contrôle, et de structures concernées."""
    pending = Anomaly.objects.pending().filter(check_name=check_name)
    return (
        pending.count(),
        pending.values("service__structure").distinct().count(),
    )
