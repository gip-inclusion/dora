"""Sélection des structures et des services audités, commune à tous les contrôles.

Un contrôle ne choisit ni les structures ni les services : il reçoit ceux que
ce module a retenus, c'est-à-dire tous les services visibles publiquement des
structures les plus actives. Les règles propres à un contrôle (par exemple
laisser de côté les services issus d'un modèle) sont appliquées par ce contrôle.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.db.models import Exists, F, Max, OuterRef, Q, QuerySet
from django.db.models.functions import TruncWeek

from dora.services.models import Service
from dora.structures.models import Structure
from dora.users.models import User

DEFAULT_LIMIT = 1000

# Taille des lots de structures dont on charge les services.
_CHUNK_SIZE = 200


class SelectionError(Exception):
    """`structure_slug` ne désigne aucune structure à auditer : le message dit pourquoi."""


# Services
# ---------------------------------------


def exposed_services(**filters) -> QuerySet[Service]:
    """Services visibles publiquement, avec leurs thématiques et leurs besoins."""
    return (
        Service.objects.publicly_exposed()
        .filter(**filters)
        .select_related("structure")
        .prefetch_related("categories", "subcategories")
        .order_by("structure_id", "id")
    )


def exposed_service_ids(service_ids: Iterable) -> set:
    """Parmi ces services, ceux qui sont visibles publiquement aujourd'hui."""
    return set(
        Service.objects.publicly_exposed()
        .filter(id__in=list(service_ids))
        .values_list("id", flat=True)
    )


# Structures
# ---------------------------------------


def reachable_admins(structure: Structure) -> list[User]:
    """Administrateurs de la structure dont le compte est actif et validé.

    Sert au moment de notifier : une structure sans administrateur joignable
    est auditée comme les autres.
    """
    return list(
        User.objects.filter(
            membership__structure=structure,
            membership__is_admin=True,
            is_active=True,
            is_valid=True,
        )
        .distinct()
        .order_by("email")
    )


def _has_exposed_service() -> Exists:
    return Exists(Service.objects.publicly_exposed().filter(structure=OuterRef("pk")))


# Classement
# ---------------------------------------


def recent_activity(structures: QuerySet[Structure]) -> QuerySet[Structure]:
    """Activité récente : dernière modification d'un service, puis dernière connexion.

    Les dates sont tronquées à la semaine : la dernière modification pèse le plus,
    et la dernière connexion d'un membre départage les structures d'une même
    semaine. L'identifiant rend l'ordre déterministe.
    """
    return (
        structures.annotate(
            # tous les services de la structure, visibles ou non, hors modèles
            last_edit=Max(
                "services__modification_date", filter=Q(services__is_model=False)
            ),
            last_login=Max("membership__user__last_login"),
        )
        .annotate(
            last_edit_week=TruncWeek("last_edit"),
            last_login_week=TruncWeek("last_login"),
        )
        .order_by(
            F("last_edit_week").desc(nulls_last=True),
            F("last_login_week").desc(nulls_last=True),
            "id",
        )
    )


# Point d'entrée
# ---------------------------------------


@dataclass
class Selection:
    # structures retenues, dans l'ordre du classement
    structures: list[Structure] = field(default_factory=list)
    # leurs services visibles publiquement, dans le même ordre
    services: list[Service] = field(default_factory=list)


def select(
    *,
    limit: int | None = DEFAULT_LIMIT,
    structure_slug: str | None = None,
) -> Selection:
    """Retient les structures à auditer et leurs services visibles publiquement.

    Une structure est retenue si elle n'est pas obsolète et a au moins un
    service visible publiquement. Avec `structure_slug`, le classement et la
    limite sont ignorés ; les exclusions s'appliquent toujours, et celle qui
    écarte la structure est levée.
    """
    if structure_slug is not None:
        return _select_single(structure_slug)

    candidates = recent_activity(
        Structure.objects.filter(is_obsolete=False).filter(_has_exposed_service())
    )
    structures = list(candidates if limit is None else candidates[:limit])

    selection = Selection(structures=structures)
    for start in range(0, len(structures), _CHUNK_SIZE):
        chunk = structures[start : start + _CHUNK_SIZE]
        services_by_structure = defaultdict(list)
        for service in exposed_services(structure__in=chunk):
            services_by_structure[service.structure_id].append(service)
        for structure in chunk:
            selection.services.extend(services_by_structure[structure.id])

    return selection


def _select_single(slug: str) -> Selection:
    structure = Structure.objects.filter(slug=slug).first()
    if structure is None:
        raise SelectionError(f"Aucune structure avec le slug « {slug} »")
    if structure.is_obsolete:
        raise SelectionError(f"La structure « {slug} » est exclue : structure obsolète")

    services = list(exposed_services(structure=structure))
    if not services:
        raise SelectionError(
            f"La structure « {slug} » est exclue : aucun service visible publiquement"
        )

    return Selection(structures=[structure], services=services)
