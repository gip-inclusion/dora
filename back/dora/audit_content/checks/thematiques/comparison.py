"""Empreintes des textes et des prompts, et comparaison d'une extraction aux
thématiques portées par un service."""

import hashlib
import json
import re
from pathlib import Path

from django.db import models

from dora.audit_content.checks.base import DetectedAnomaly
from dora.audit_content.models import ThematiquesExtraction
from dora.services.models import Service

from .extraction import user_message

# Descriptions des 16 catégories, copiées telles quelles de l'exploration.
CATEGORY_PATH = Path(__file__).parent / "category.md"

# Un service qui ne porte qu'une catégorie est mis de côté : on ne peut pas la
# lui retirer sans en proposer une autre.
MIN_CARRIED_CATEGORIES = 2

_CATEGORY_HEADING = re.compile(r"^## (?P<slug>[a-z0-9-]+) — (?P<label>.+)$", re.M)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_hash(*, name: str | None, description: str | None) -> str:
    """Empreinte du texte d'un service : celle du message envoyé au modèle."""
    return _sha256(user_message(name=name, description=description))


def prompt_hash(*, system_prompt: str, schema: dict, categories_markdown: str) -> str:
    """Empreinte de tout ce qui, hors du texte, détermine une extraction.

    En changer une partie déclenche de nouvelles extractions.
    """
    return _sha256(
        json.dumps(
            [system_prompt, schema, categories_markdown],
            sort_keys=True,
            ensure_ascii=False,
        )
    )


def parse_categories(markdown: str) -> dict[str, str]:
    """Catégories décrites dans `category.md` : valeur → libellé."""
    return {
        match["slug"]: match["label"].strip()
        for match in _CATEGORY_HEADING.finditer(markdown)
    }


def rated_categories() -> set[str]:
    """Catégories que le modèle note : celles de `category.md`."""
    return set(parse_categories(CATEGORY_PATH.read_text(encoding="utf-8")))


def carried_categories(service: Service) -> set[str]:
    """Catégories portées par un service.

    Union de ses catégories et du préfixe de chacune de ses sous-catégories :
    seul le formulaire d'édition garde les deux listes cohérentes.
    Les catégories et sous-catégories obsolètes ne sont pas comptées (elles sont
    masquées par le manager par défaut de ces modèles).
    """
    categories = {category.value for category in service.categories.all()}
    categories |= {
        subcategory.value.split("--")[0] for subcategory in service.subcategories.all()
    }
    return categories


class SetAside(models.TextChoices):
    """Raisons de ne relever aucune anomalie sur un service, quoi qu'en dise
    l'extraction de son texte."""

    TEMPLATED = "templated", "services issus d'un modèle"
    SINGLE_CATEGORY = "single_category", "services à une seule thématique"


def set_aside(service: Service) -> SetAside | None:
    """Raison de mettre ce service de côté, s'il y en a une."""
    if service.model_id is not None:
        return SetAside.TEMPLATED
    if len(carried_categories(service)) < MIN_CARRIED_CATEGORIES:
        return SetAside.SINGLE_CATEGORY
    return None


def compare(
    *,
    service: Service,
    extraction: ThematiquesExtraction | None,
    rated: set[str] | None = None,
) -> list[DetectedAnomaly] | None:
    """Anomalies d'un service au vu de l'extraction de son texte.

    Rend `None` si le service n'a pas pu être évalué (extraction absente ou en
    échec) : ses anomalies sont alors laissées telles quelles. Un texte non
    informatif est évalué et ne donne aucune anomalie, pas plus qu'un service
    mis de côté (`set_aside`).

    Une catégorie portée et notée `none` par le modèle, donc absente des notes
    enregistrées, est une anomalie ; `plausible` suffit à l'écarter. Une catégorie
    que le modèle ne note pas (absente de `category.md`) n'en est jamais une.
    """
    if extraction is None or extraction.error:
        return None
    if not extraction.informative or set_aside(service) is not None:
        return []

    if rated is None:
        rated = rated_categories()

    subcategories = sorted(
        subcategory.value for subcategory in service.subcategories.all()
    )
    return [
        DetectedAnomaly(
            service_id=service.id,
            key=category,
            details={
                "extraction_id": extraction.pk,
                # besoins portés dans cette thématique au moment de la détection
                "subcategories": [
                    value for value in subcategories if value.split("--")[0] == category
                ],
            },
        )
        for category in sorted(carried_categories(service) & rated)
        if category not in extraction.ratings
    ]
