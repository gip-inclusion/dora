from datetime import UTC, datetime, timedelta

import pytest

from dora.audit_content import anomalies as store
from dora.audit_content.models import Anomaly
from dora.core.test_utils import make_published_service, make_structure

from .conftest import FakeCheck
from .factories import make_anomaly

FIRST_RUN = datetime(2026, 11, 2, 9, tzinfo=UTC)
SECOND_RUN = datetime(2026, 11, 9, 9, tzinfo=UTC)


def make_flagged_service(**kwargs):
    return make_published_service(name=f"Atelier {FakeCheck.MARKER}", **kwargs)


def run_fake_check(services):
    return FakeCheck().run(services, wet_run=True)


def snapshot_of(anomaly):
    """Tout ce qu'un rafraîchissement pourrait modifier sur une anomalie."""
    anomaly.refresh_from_db()
    return (
        anomaly.details,
        anomaly.detected_at,
        anomaly.last_seen_at,
        anomaly.reported_at,
        anomaly.recipients,
        anomaly.resolution,
    )


# Rafraîchissement


def test_refresh_creates_the_anomalies_newly_detected():
    flagged = make_flagged_service()
    clean = make_published_service(name="Atelier")

    outcome = store.refresh("fake", run_fake_check([flagged, clean]), now=FIRST_RUN)

    anomaly = Anomaly.objects.get()
    assert anomaly.check_name == "fake"
    assert anomaly.service == flagged
    assert anomaly.key == "marker"
    assert anomaly.details == {"name": flagged.name}
    assert anomaly.detected_at == FIRST_RUN
    assert anomaly.last_seen_at == FIRST_RUN
    assert anomaly.is_pending
    assert (outcome.created, outcome.confirmed, outcome.deleted) == (1, 0, 0)


def test_refresh_moves_last_seen_at_of_a_pending_anomaly_detected_again():
    flagged = make_flagged_service()
    store.refresh("fake", run_fake_check([flagged]), now=FIRST_RUN)

    outcome = store.refresh("fake", run_fake_check([flagged]), now=SECOND_RUN)

    anomaly = Anomaly.objects.get()
    assert anomaly.detected_at == FIRST_RUN
    assert anomaly.last_seen_at == SECOND_RUN
    assert (outcome.created, outcome.confirmed, outcome.deleted) == (0, 1, 0)


def test_refresh_deletes_a_pending_anomaly_no_longer_detected():
    service = make_flagged_service()
    store.refresh("fake", run_fake_check([service]), now=FIRST_RUN)
    service.name = "Atelier"
    service.save()

    outcome = store.refresh("fake", run_fake_check([service]), now=SECOND_RUN)

    assert not Anomaly.objects.exists()
    assert (outcome.created, outcome.confirmed, outcome.deleted) == (0, 0, 1)


@pytest.mark.parametrize("detected_again", [True, False])
@pytest.mark.parametrize(
    "state",
    [
        pytest.param({"reported_at": FIRST_RUN, "recipients": [12]}, id="reported"),
        pytest.param(
            {"resolution": Anomaly.Resolution.KEPT, "resolved_at": FIRST_RUN},
            id="resolved",
        ),
        pytest.param(
            {
                "reported_at": FIRST_RUN,
                "resolution": Anomaly.Resolution.DISMISSED,
                "resolved_at": FIRST_RUN,
            },
            id="reported-and-resolved",
        ),
    ],
)
def test_refresh_keeps_reported_and_resolved_anomalies(state, detected_again):
    name = f"Atelier {FakeCheck.MARKER}" if detected_again else "Atelier"
    service = make_published_service(name=name)
    anomaly = make_anomaly(
        service=service,
        check_name="fake",
        key=FakeCheck.KEY,
        detected_at=FIRST_RUN,
        **state,
    )
    before = snapshot_of(anomaly)

    outcome = store.refresh("fake", run_fake_check([service]), now=SECOND_RUN)

    assert list(Anomaly.objects.all()) == [anomaly]
    assert snapshot_of(anomaly) == before
    assert (outcome.created, outcome.confirmed, outcome.deleted) == (0, 0, 0)


def test_refresh_leaves_anomalies_of_unassessed_services_untouched():
    # détecté auparavant, mais le contrôle ne sait plus évaluer le service
    unassessed = make_published_service(name=f"Atelier {FakeCheck.UNASSESSED_MARKER}")
    kept = make_anomaly(
        service=unassessed, check_name="fake", key=FakeCheck.KEY, detected_at=FIRST_RUN
    )
    # absent des services passés au contrôle
    elsewhere = make_anomaly(
        check_name="fake", key=FakeCheck.KEY, detected_at=FIRST_RUN
    )
    before = snapshot_of(kept), snapshot_of(elsewhere)

    store.refresh("fake", run_fake_check([unassessed]), now=SECOND_RUN)

    assert set(Anomaly.objects.all()) == {kept, elsewhere}
    assert (snapshot_of(kept), snapshot_of(elsewhere)) == before


def test_refresh_leaves_anomalies_of_another_check_untouched():
    service = make_published_service(name="Atelier")
    other = make_anomaly(
        service=service, check_name="other", key=FakeCheck.KEY, detected_at=FIRST_RUN
    )
    before = snapshot_of(other)

    store.refresh("fake", run_fake_check([service]), now=SECOND_RUN)

    assert list(Anomaly.objects.all()) == [other]
    assert snapshot_of(other) == before


def test_refresh_ignores_a_anomaly_detected_on_an_unassessed_service():
    service = make_flagged_service()
    result = run_fake_check([service])
    result.assessed = []

    store.refresh("fake", result, now=FIRST_RUN)

    assert not Anomaly.objects.exists()


# Anomalies en attente, par structure


def test_pending_by_structure_groups_and_orders_by_oldest_pending_anomaly():
    low, high = sorted([make_structure(), make_structure()], key=lambda s: s.id)
    recent = make_structure()

    # `high` et `low` : même anomalie la plus ancienne, l'identifiant départage
    high_old = make_anomaly(
        service=make_published_service(structure=high), detected_at=FIRST_RUN
    )
    high_new = make_anomaly(
        service=make_published_service(structure=high), detected_at=SECOND_RUN
    )
    low_old = make_anomaly(
        service=make_published_service(structure=low), detected_at=FIRST_RUN
    )
    recent_only = make_anomaly(
        service=make_published_service(structure=recent),
        detected_at=FIRST_RUN + timedelta(days=1),
    )
    # ni signalée, ni résolue : sinon l'anomalie n'est plus en attente
    make_anomaly(
        service=make_published_service(structure=recent),
        detected_at=FIRST_RUN - timedelta(days=30),
        reported_at=FIRST_RUN,
    )
    make_anomaly(
        service=make_published_service(structure=recent),
        detected_at=FIRST_RUN - timedelta(days=30),
        resolution=Anomaly.Resolution.DISMISSED,
    )

    groups = store.pending_by_structure("fake")

    assert [(group.structure, group.anomalies) for group in groups] == [
        (low, [low_old]),
        (high, [high_old, high_new]),
        (recent, [recent_only]),
    ]


def test_pending_by_structure_only_returns_the_anomalies_of_the_check():
    structure = make_structure()
    service = make_published_service(structure=structure)
    fake = make_anomaly(service=service, check_name="fake")
    make_anomaly(service=service, check_name="other")
    # une structure sans anomalie de ce contrôle n'apparaît pas
    make_anomaly(check_name="other")

    groups = store.pending_by_structure("fake")

    assert [(group.structure, group.anomalies) for group in groups] == [
        (structure, [fake])
    ]


def test_pending_by_structure_loads_what_the_email_reads(django_assert_num_queries):
    for _ in range(3):
        make_anomaly()

    # le nombre de requêtes ne dépend pas du nombre d'anomalies
    with django_assert_num_queries(2):
        groups = store.pending_by_structure("fake")

    with django_assert_num_queries(0):
        for group in groups:
            for anomaly in group.anomalies:
                assert anomaly.service.structure == group.structure
                list(anomaly.service.subcategories.all())


def test_pending_by_structure_filters_by_structure():
    structure = make_structure()
    anomaly = make_anomaly(service=make_published_service(structure=structure))
    make_anomaly()

    groups = store.pending_by_structure("fake", structure=structure)

    assert [(group.structure, group.anomalies) for group in groups] == [
        (structure, [anomaly])
    ]


# Signalement


def test_mark_reported_sets_reported_at_and_recipients_on_the_given_anomalies_only():
    first = make_anomaly(key="a")
    second = make_anomaly(key="b")
    other = make_anomaly(key="c")

    # les destinataires sont désignés par leur identifiant, jamais par leur adresse
    store.mark_reported([first, second], recipient_ids=[12, 7], now=SECOND_RUN)

    for anomaly in (first, second):
        anomaly.refresh_from_db()
        assert anomaly.reported_at == SECOND_RUN
        assert anomaly.recipients == [12, 7]
        assert not anomaly.is_pending
    other.refresh_from_db()
    assert other.reported_at is None
    assert other.recipients == []
    assert other.is_pending
