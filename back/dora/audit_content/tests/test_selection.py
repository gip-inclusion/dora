import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from dora.audit_content.selection import SelectionError, select
from dora.core.test_utils import (
    make_model,
    make_published_service,
    make_service,
    make_structure,
    make_user,
)
from dora.services.enums import ServiceStatus
from dora.services.models import Service

from .factories import (
    TWO_CATEGORIES,
    make_admin,
    make_audited_structure,
    make_eligible_service,
)

# Le lundi 2 novembre 2026 ouvre une semaine ; le 28 octobre est dans la précédente.
PREVIOUS_WEEK = datetime(2026, 10, 28, 12, tzinfo=UTC)
TUESDAY = datetime(2026, 11, 3, 12, tzinfo=UTC)
THURSDAY = datetime(2026, 11, 5, 12, tzinfo=UTC)
LATER = datetime(2026, 11, 20, 12, tzinfo=UTC)

LOW_ID = uuid.UUID(int=1)
HIGH_ID = uuid.UUID(int=2)


def make_structure_with_admin(**kwargs):
    structure = make_structure(**kwargs)
    make_admin(structure)
    return structure


# Services retenus


def test_publicly_exposed_service_is_selected():
    structure = make_structure_with_admin()
    service = make_eligible_service(structure)

    result = select()

    assert result.structures == [structure]
    assert result.services == [service]


@pytest.mark.parametrize(
    "make_hidden_service",
    [
        pytest.param(
            lambda structure: make_service(
                structure=structure,
                status=ServiceStatus.DRAFT,
                categories=TWO_CATEGORIES,
            ),
            id="unpublished",
        ),
        pytest.param(
            lambda structure: make_eligible_service(
                structure,
                suspension_date=timezone.localdate() - timedelta(days=1),
            ),
            id="suspended",
        ),
    ],
)
def test_service_not_publicly_exposed_is_left_out(make_hidden_service):
    structure = make_structure_with_admin()
    exposed = make_eligible_service(structure)
    make_hidden_service(structure)

    result = select()

    assert result.services == [exposed]


@pytest.mark.parametrize(
    "make_other_service",
    [
        pytest.param(
            lambda structure: make_eligible_service(
                structure, model=make_model(structure=structure)
            ),
            id="templated",
        ),
        pytest.param(
            lambda structure: make_published_service(
                structure=structure, categories="mobilite"
            ),
            id="single-category",
        ),
    ],
)
def test_selection_leaves_the_rules_of_a_check_to_the_check(make_other_service):
    # issu d'un modèle ou à une seule thématique : c'est au contrôle d'en juger
    structure = make_structure_with_admin()
    service = make_other_service(structure)

    result = select()

    assert result.structures == [structure]
    assert result.services == [service]


# Exclusions de structures


def test_obsolete_structure_is_excluded():
    make_audited_structure(is_obsolete=True)

    assert select().structures == []


def test_structure_without_publicly_exposed_service_is_excluded():
    structure = make_structure_with_admin()
    make_service(
        structure=structure, status=ServiceStatus.DRAFT, categories=TWO_CATEGORIES
    )

    assert select().structures == []


@pytest.mark.parametrize(
    "make_member",
    [
        # Une structure sans aucun membre n'est pas dans ce cas : DORA ne tient
        # pas ses services pour visibles publiquement (structure orpheline).
        pytest.param(
            lambda structure: make_user(structure=structure, is_admin=False),
            id="no-admin",
        ),
        pytest.param(
            lambda structure: make_admin(structure, is_active=False),
            id="inactive-admin",
        ),
        pytest.param(
            lambda structure: make_admin(structure, is_valid=False),
            id="admin-not-validated",
        ),
    ],
)
def test_structure_without_reachable_admin_is_kept(make_member):
    # c'est au moment de notifier qu'on regarde qui peut recevoir l'e-mail
    structure = make_structure()
    make_member(structure)
    make_eligible_service(structure)

    assert select().structures == [structure]


def test_france_travail_agency_is_kept():
    structure = make_audited_structure(code_safir_ft="02012")

    assert select().structures == [structure]


# Classement `recent_activity`


def test_more_recent_service_edit_ranks_first():
    older = make_audited_structure(edited_at=PREVIOUS_WEEK, last_login=LATER)
    newer = make_audited_structure(edited_at=TUESDAY, last_login=PREVIOUS_WEEK)

    assert select().structures == [newer, older]


def test_edits_in_the_same_week_tie_and_last_login_breaks_the_tie():
    # La modification la plus récente de la semaine ne l'emporte pas.
    first = make_audited_structure(id=HIGH_ID, edited_at=TUESDAY, last_login=LATER)
    second = make_audited_structure(
        id=LOW_ID, edited_at=THURSDAY, last_login=PREVIOUS_WEEK
    )

    assert select().structures == [first, second]


def test_logins_in_the_same_week_tie_and_structure_id_decides():
    # Ni la modification, ni la connexion la plus récente ne l'emportent.
    second = make_audited_structure(id=HIGH_ID, edited_at=THURSDAY, last_login=THURSDAY)
    first = make_audited_structure(id=LOW_ID, edited_at=TUESDAY, last_login=TUESDAY)

    assert select().structures == [first, second]


def test_edit_on_a_service_not_selected_counts_for_the_ranking():
    structure = make_audited_structure(id=HIGH_ID, edited_at=PREVIOUS_WEEK)
    make_service(
        structure=structure, status=ServiceStatus.DRAFT, modification_date=LATER
    )
    other = make_audited_structure(id=LOW_ID, edited_at=TUESDAY)

    assert select().structures == [structure, other]


def test_edit_on_a_template_does_not_count_for_the_ranking():
    structure = make_audited_structure(id=LOW_ID, edited_at=PREVIOUS_WEEK)
    template = make_model(structure=structure)
    Service.including_models.filter(pk=template.pk).update(modification_date=LATER)
    other = make_audited_structure(id=HIGH_ID, edited_at=TUESDAY)

    assert select().structures == [other, structure]


def test_structure_whose_members_never_logged_in_sorts_last_within_its_week():
    never = make_audited_structure(id=LOW_ID, edited_at=THURSDAY, last_login=None)
    logged = make_audited_structure(
        id=HIGH_ID, edited_at=TUESDAY, last_login=datetime(2020, 1, 1, tzinfo=UTC)
    )
    # une modification plus ancienne passe tout de même après
    older = make_audited_structure(edited_at=PREVIOUS_WEEK, last_login=LATER)

    assert select().structures == [logged, never, older]


def test_last_login_of_any_member_counts():
    first = make_audited_structure(id=HIGH_ID, edited_at=TUESDAY, last_login=None)
    make_user(structure=first, last_login=LATER)
    second = make_audited_structure(id=LOW_ID, edited_at=TUESDAY, last_login=TUESDAY)

    assert select().structures == [first, second]


# Registre des classements


# Limite


def test_limit_keeps_the_first_structures_of_the_ranking():
    third = make_audited_structure(edited_at=datetime(2026, 10, 1, tzinfo=UTC))
    first = make_audited_structure(edited_at=LATER)
    second = make_audited_structure(edited_at=TUESDAY)

    result = select(limit=2)

    assert result.structures == [first, second]
    assert {service.structure_id for service in result.services} == {
        first.id,
        second.id,
    }
    assert third not in result.structures


def test_excluded_structure_does_not_count_towards_the_limit():
    # la plus récente, mais sans service visible publiquement
    excluded = make_structure_with_admin()
    make_service(
        structure=excluded, status=ServiceStatus.DRAFT, modification_date=LATER
    )
    kept = make_audited_structure(edited_at=PREVIOUS_WEEK)

    assert select(limit=1).structures == [kept]


# Une seule structure


def test_single_structure_bypasses_ranking_and_limit():
    make_audited_structure(edited_at=LATER)
    older = make_audited_structure(edited_at=PREVIOUS_WEEK)

    result = select(limit=0, structure_slug=older.slug)

    assert result.structures == [older]
    assert [service.structure_id for service in result.services] == [older.id]


def make_obsolete_structure():
    return make_audited_structure(is_obsolete=True)


def make_structure_without_exposed_service():
    structure = make_structure_with_admin()
    make_service(structure=structure, status=ServiceStatus.DRAFT)
    return structure


def test_single_structure_without_reachable_admin_is_selected():
    structure = make_structure()
    make_user(structure=structure, is_admin=False)
    service = make_published_service(structure=structure, categories="mobilite")

    result = select(structure_slug=structure.slug)

    assert result.structures == [structure]
    assert result.services == [service]


@pytest.mark.parametrize(
    ("make_excluded_structure", "reason"),
    [
        (make_obsolete_structure, "structure obsolète"),
        (make_structure_without_exposed_service, "aucun service visible publiquement"),
    ],
)
def test_single_excluded_structure_reports_its_exclusion(
    make_excluded_structure, reason
):
    structure = make_excluded_structure()

    with pytest.raises(SelectionError) as excinfo:
        select(structure_slug=structure.slug)

    assert structure.slug in str(excinfo.value)
    assert reason in str(excinfo.value)


def test_single_structure_with_unknown_slug_raises_a_clear_error():
    with pytest.raises(SelectionError) as excinfo:
        select(structure_slug="inconnue")

    assert "inconnue" in str(excinfo.value)
