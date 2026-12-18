from dora.audit_content.models import Anomaly, ThematiquesExtraction
from dora.core.test_utils import (
    make_published_service,
    make_structure,
    make_user,
)


def make_anomaly(*, service=None, check_name="fake", key="marker", **kwargs):
    return Anomaly.objects.create(
        service=service or make_published_service(),
        check_name=check_name,
        key=key,
        **kwargs,
    )


def make_extraction(
    *,
    text_hash="0" * 64,
    model="claude-test",
    prompt_hash="1" * 64,
    informative=True,
    **kwargs,
):
    return ThematiquesExtraction.objects.create(
        text_hash=text_hash,
        model=model,
        prompt_hash=prompt_hash,
        informative=informative,
        **kwargs,
    )


TWO_CATEGORIES = "mobilite,numerique"


def make_admin(structure, **kwargs):
    """Un administrateur joignable (compte actif et validé) de la structure."""
    return make_user(structure=structure, is_admin=True, **kwargs)


def make_eligible_service(structure, *, categories=TWO_CATEGORIES, **kwargs):
    """Un service publié, hors modèle, portant deux catégories : le contrôle
    `thematiques` peut y relever une anomalie."""
    return make_published_service(structure=structure, categories=categories, **kwargs)


def make_audited_structure(*, edited_at=None, last_login=None, **kwargs):
    """Une structure retenue par la sélection, qui peut aussi être notifiée : un
    service visible publiquement, un admin joignable."""
    structure = make_structure(**kwargs)
    make_admin(structure, last_login=last_login)
    service_kwargs = {"modification_date": edited_at} if edited_at else {}
    make_eligible_service(structure, **service_kwargs)
    return structure
