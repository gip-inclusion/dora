from datetime import UTC, datetime

import pytest
from freezegun import freeze_time

from dora.audit_content import anomalies as store
from dora.audit_content.models import Anomaly
from dora.core.test_utils import make_published_service, make_structure, make_user

from .conftest import FakeCheck
from .factories import make_anomaly

FIRST_OPENING = datetime(2026, 11, 2, 9, tzinfo=UTC)
LATER = datetime(2026, 11, 9, 9, tzinfo=UTC)

METHODS = ["get", "post"]


def url(anomaly_id):
    return f"/audit-content/anomalies/{anomaly_id}/"


def call(api_client, method, anomaly_id):
    data = {"decision": "kept"} if method == "post" else None
    return getattr(api_client, method)(url(anomaly_id), data)


@pytest.fixture
def structure():
    return make_structure()


@pytest.fixture
def service(structure):
    return make_published_service(
        structure=structure,
        name=f"Atelier {FakeCheck.MARKER}",
        description="Une description.",
        categories="mobilite,numerique",
        subcategories="mobilite--preparer-un-permis",
    )


@pytest.fixture
def anomaly(fake_check, service):
    return make_anomaly(service=service, check_name="fake", key=FakeCheck.KEY)


@pytest.fixture
def member(structure):
    return make_user(structure=structure)


def state_of(anomaly):
    anomaly.refresh_from_db()
    return {
        field.name: getattr(anomaly, field.attname)
        for field in Anomaly._meta.concrete_fields
    }


# Accès


@pytest.mark.parametrize("method", METHODS)
def test_anonymous_access_is_refused(api_client, anomaly, method):
    before = state_of(anomaly)

    response = call(api_client, method, anomaly.pk)

    assert response.status_code == 401
    assert state_of(anomaly) == before


@pytest.mark.parametrize("method", METHODS)
def test_user_who_cannot_edit_the_service_gets_a_not_found(api_client, anomaly, method):
    api_client.force_authenticate(user=make_user(structure=make_structure()))
    before = state_of(anomaly)

    response = call(api_client, method, anomaly.pk)

    assert response.status_code == 404
    assert state_of(anomaly) == before


@pytest.mark.parametrize("method", METHODS)
def test_unknown_anomaly_gets_a_not_found(api_client, anomaly, member, method):
    api_client.force_authenticate(user=member)

    response = call(api_client, method, anomaly.pk + 1)

    assert response.status_code == 404


@pytest.mark.parametrize("method", METHODS)
def test_staff_user_can_review_any_anomaly(api_client, anomaly, method):
    api_client.force_authenticate(user=make_user(is_staff=True))

    assert call(api_client, method, anomaly.pk).status_code == 200


# Lecture


def test_get_returns_the_service_and_the_description_of_the_anomaly(
    api_client, anomaly, member, service, structure
):
    api_client.force_authenticate(user=member)

    response = api_client.get(url(anomaly.pk))

    assert response.status_code == 200
    assert response.json() == {
        "id": anomaly.pk,
        "check": "fake",
        "key": "marker",
        # ce que le contrôle dit de l'anomalie
        "label": "Anomalie factice",
        "highlightedCategories": ["mobilite"],
        "highlightedSubcategories": ["mobilite--preparer-un-permis"],
        "resolution": None,
        "service": {
            "slug": service.slug,
            "name": service.name,
            "description": "Une description.",
            "structureName": structure.name,
            "categories": [
                {"value": "mobilite", "label": "Mobilité"},
                {"value": "numerique", "label": "Numérique"},
            ],
            "subcategories": [
                {
                    "value": "mobilite--preparer-un-permis",
                    "label": service.subcategories.get().label,
                },
            ],
        },
    }


def test_get_sets_viewed_at_and_viewed_by_once(api_client, anomaly, member, service):
    other_member = make_user(structure=service.structure)
    before = state_of(anomaly)
    service_modification_date = service.modification_date

    api_client.force_authenticate(user=member)
    with freeze_time(FIRST_OPENING):
        api_client.get(url(anomaly.pk))

    after_first_opening = state_of(anomaly)
    assert after_first_opening == before | {
        "viewed_at": FIRST_OPENING,
        "viewed_by": member.pk,
    }

    # ni une autre personne, ni la même plus tard, ne remplacent la première ouverture
    for user in (other_member, member):
        api_client.force_authenticate(user=user)
        with freeze_time(LATER):
            response = api_client.get(url(anomaly.pk))
        assert response.status_code == 200

    assert state_of(anomaly) == after_first_opening
    service.refresh_from_db()
    assert service.modification_date == service_modification_date


def test_opening_by_staff_is_not_recorded(api_client, anomaly, member):
    before = state_of(anomaly)

    # l'équipe qui vérifie une campagne ne compte pas parmi les consultations…
    api_client.force_authenticate(user=make_user(is_staff=True))
    with freeze_time(FIRST_OPENING):
        response = api_client.get(url(anomaly.pk))

    assert response.status_code == 200
    assert state_of(anomaly) == before

    # … et ne prend pas la place de la première ouverture par la structure
    api_client.force_authenticate(user=member)
    with freeze_time(LATER):
        api_client.get(url(anomaly.pk))

    assert state_of(anomaly) == before | {"viewed_at": LATER, "viewed_by": member.pk}


# Décision


@pytest.mark.parametrize(
    "decision", [Anomaly.Resolution.KEPT, Anomaly.Resolution.REMOVAL_CONFIRMED]
)
def test_post_records_the_decision_and_leaves_the_service_unchanged(
    api_client, anomaly, member, service, decision
):
    before = state_of(anomaly)
    service_modification_date = service.modification_date
    api_client.force_authenticate(user=member)

    with freeze_time(LATER):
        response = api_client.post(url(anomaly.pk), {"decision": decision.value})

    assert response.status_code == 200
    assert response.json()["resolution"] == decision.value
    assert state_of(anomaly) == before | {
        "resolution": decision.value,
        "resolved_at": LATER,
        "resolved_by": member.pk,
    }
    # la décision est seulement enregistrée : le service garde ses thématiques
    service.refresh_from_db()
    assert service.modification_date == service_modification_date
    assert {c.value for c in service.categories.all()} == {"mobilite", "numerique"}
    assert {s.value for s in service.subcategories.all()} == {
        "mobilite--preparer-un-permis"
    }


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({"decision": "nope"}, id="unknown"),
        pytest.param({"decision": "dismissed"}, id="dismissed"),
        pytest.param({"decision": ""}, id="empty"),
        pytest.param({}, id="missing"),
    ],
)
def test_post_of_an_invalid_decision_is_refused(api_client, anomaly, member, data):
    before = state_of(anomaly)
    api_client.force_authenticate(user=member)

    response = api_client.post(url(anomaly.pk), data)

    assert response.status_code == 400
    assert state_of(anomaly) == before


@pytest.mark.parametrize(
    "resolution",
    [
        Anomaly.Resolution.KEPT,
        Anomaly.Resolution.REMOVAL_CONFIRMED,
        Anomaly.Resolution.DISMISSED,
    ],
)
def test_post_on_a_resolved_anomaly_changes_nothing_and_returns_its_outcome(
    api_client, service, member, fake_check, resolution
):
    anomaly = make_anomaly(
        service=service,
        check_name="fake",
        resolution=resolution,
        resolved_at=FIRST_OPENING,
        resolved_by=make_user(),
    )
    before = state_of(anomaly)
    api_client.force_authenticate(user=member)
    other_decision = (
        Anomaly.Resolution.KEPT
        if resolution != Anomaly.Resolution.KEPT
        else Anomaly.Resolution.REMOVAL_CONFIRMED
    )

    with freeze_time(LATER):
        response = api_client.post(url(anomaly.pk), {"decision": other_decision.value})

    assert response.status_code == 200
    assert response.json()["resolution"] == resolution.value
    assert state_of(anomaly) == before


def test_resolved_anomaly_is_not_recreated_by_the_next_refresh(
    api_client, anomaly, member, service
):
    api_client.force_authenticate(user=member)
    api_client.post(url(anomaly.pk), {"decision": "kept"})
    before = state_of(anomaly)

    # le contrôle relève à nouveau le même problème
    result = FakeCheck().run([service], wet_run=True)
    assert [detected.key for detected in result.anomalies] == [anomaly.key]
    store.refresh("fake", result, now=LATER)

    assert Anomaly.objects.count() == 1
    assert state_of(anomaly) == before


def test_anomaly_of_a_check_that_no_longer_exists_gets_a_not_found(
    api_client, service, member, fake_check
):
    anomaly = make_anomaly(service=service, check_name="gone")
    api_client.force_authenticate(user=member)

    assert api_client.get(url(anomaly.pk)).status_code == 404
