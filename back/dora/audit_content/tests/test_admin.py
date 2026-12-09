from datetime import UTC, datetime

import pytest
from django.urls import reverse

from dora.audit_content.models import Anomaly
from dora.core.test_utils import make_published_service, make_structure, make_user

from .factories import make_anomaly, make_extraction

ANOMALY_LIST = "admin:audit_content_anomaly_changelist"
EXTRACTION_LIST = "admin:audit_content_thematiquesextraction_changelist"

NOW = datetime(2026, 11, 2, 9, tzinfo=UTC)


def results(response):
    return set(response.context["cl"].result_list)


@pytest.fixture
def anomalies():
    """Une anomalie par état, chacune dans sa structure."""

    def make(label, **kwargs):
        structure = make_structure(name=f"Structure {label}")
        service = make_published_service(structure=structure, name=f"Service {label}")
        return make_anomaly(service=service, **kwargs)

    return {
        "pending": make("en attente"),
        "other_check": make("autre", check_name="other"),
        "reported": make("signalé", reported_at=NOW, recipients=[12]),
        "viewed": make(
            "consulté", reported_at=NOW, viewed_at=NOW, viewed_by=make_user()
        ),
        "kept": make(
            "conservé",
            reported_at=NOW,
            viewed_at=NOW,
            resolution=Anomaly.Resolution.KEPT,
            resolved_at=NOW,
            resolved_by=make_user(),
        ),
        "dismissed": make(
            "écarté", resolution=Anomaly.Resolution.DISMISSED, resolved_at=NOW
        ),
    }


# Anomalies


def test_anomaly_list_loads_for_a_staff_user(admin_client, anomalies):
    response = admin_client.get(reverse(ANOMALY_LIST))

    assert response.status_code == 200
    assert results(response) == set(anomalies.values())
    content = response.content.decode()
    assert "Service en attente" in content
    assert "Structure en attente" in content


def test_anomaly_list_is_refused_to_a_non_staff_user(client):
    client.force_login(make_user())

    response = client.get(reverse(ANOMALY_LIST))

    assert response.status_code == 302


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        pytest.param({"check_name": "other"}, {"other_check"}, id="check"),
        pytest.param({"state": "pending"}, {"pending", "other_check"}, id="pending"),
        pytest.param(
            {"state": "reported"}, {"reported", "viewed", "kept"}, id="reported"
        ),
        pytest.param({"viewed": "yes"}, {"viewed", "kept"}, id="viewed"),
        pytest.param(
            {"viewed": "no"},
            {"pending", "other_check", "reported", "dismissed"},
            id="not-viewed",
        ),
        pytest.param({"resolution__exact": "kept"}, {"kept"}, id="resolution"),
        pytest.param(
            {"resolution__isnull": "True"},
            {"pending", "other_check", "reported", "viewed"},
            id="unresolved",
        ),
        pytest.param({"q": "Service signalé"}, {"reported"}, id="search-service"),
        pytest.param({"q": "Structure consulté"}, {"viewed"}, id="search-structure"),
    ],
)
def test_anomaly_list_filters_and_search(admin_client, anomalies, query, expected):
    response = admin_client.get(reverse(ANOMALY_LIST), query)

    assert response.status_code == 200
    assert results(response) == {anomalies[name] for name in expected}


def test_anomaly_list_filters_by_structure(admin_client, anomalies):
    structure = anomalies["reported"].service.structure
    other = make_anomaly(service=make_published_service(structure=structure), key="b")

    response = admin_client.get(reverse(ANOMALY_LIST), {"structure": str(structure.pk)})

    assert response.status_code == 200
    assert results(response) == {anomalies["reported"], other}


def test_anomaly_detail_shows_the_service_and_the_details(admin_client):
    service = make_published_service(
        name="Atelier mobilité", description="Une description très précise."
    )
    anomaly = make_anomaly(
        service=service, key="numerique", details={"extraction_id": 4242}
    )

    response = admin_client.get(
        reverse("admin:audit_content_anomaly_change", args=[anomaly.pk])
    )

    assert response.status_code == 200
    content = response.content.decode()
    assert "Atelier mobilité" in content
    assert "Une description très précise." in content
    assert "extraction_id" in content
    assert "4242" in content


def test_anomaly_detail_shows_the_ratings_and_quotes_of_its_extraction(admin_client):
    service = make_published_service(
        name="Atelier mobilité",
        description="Nous préparons au permis de conduire.",
        categories="mobilite,numerique",
    )
    extraction = make_extraction(
        ratings={"mobilite": "clear", "sante": "plausible"},
        quotes=[
            {
                "category": "mobilite",
                "text": "permis de conduire",
                "found": True,
                "field": "description",
                "start": 19,
                "end": 37,
            },
            {
                "category": "sante",
                "text": "hors sujet",
                "found": False,
                "field": None,
                "start": None,
                "end": None,
            },
        ],
    )
    anomaly = make_anomaly(
        service=service,
        check_name="thematiques",
        key="numerique",
        details={"extraction_id": extraction.pk},
    )

    response = admin_client.get(
        reverse("admin:audit_content_anomaly_change", args=[anomaly.pk])
    )

    assert response.status_code == 200
    content = response.content.decode()
    # un lien vers l'extraction, puis une ligne par thématique portée par le service
    assert (
        reverse(
            "admin:audit_content_thematiquesextraction_change", args=[extraction.pk]
        )
        in content
    )
    assert "<strong>Mobilité</strong> — clear" in content
    assert "« permis de conduire »" in content
    assert "<strong>Numérique</strong> — none (thématique en question)" in content
    # les thématiques que le service ne porte pas restent sur la page de l'extraction
    assert "hors sujet" not in content


def test_anomaly_detail_without_extraction_has_no_evidence(admin_client):
    anomaly = make_anomaly(check_name="fake", details={"name": "Atelier"})

    response = admin_client.get(
        reverse("admin:audit_content_anomaly_change", args=[anomaly.pk])
    )

    assert response.status_code == 200
    assert "aucune extraction liée" in response.content.decode()


def test_anomaly_detail_shows_the_recipients_still_registered(admin_client):
    recipient = make_user(email="albert@example.org")
    deleted = make_user(email="zoe@example.org")
    anomaly = make_anomaly(reported_at=NOW, recipients=[recipient.pk, deleted.pk])
    deleted.delete()

    response = admin_client.get(
        reverse("admin:audit_content_anomaly_change", args=[anomaly.pk])
    )

    content = response.content.decode()
    assert "albert@example.org" in content
    assert "zoe@example.org" not in content
    assert "1 compte supprimé depuis" in content


def test_anomaly_list_and_detail_link_to_the_review_page(admin_client, settings):
    settings.FRONTEND_URL = "https://dora.example.org"
    anomaly = make_anomaly()
    # la page telle que la structure la voit, sans réponse présélectionnée
    link = f'href="https://dora.example.org/audit-content/{anomaly.pk}"'

    changelist = admin_client.get(reverse(ANOMALY_LIST))
    detail = admin_client.get(
        reverse("admin:audit_content_anomaly_change", args=[anomaly.pk])
    )

    assert link in changelist.content.decode()
    assert link in detail.content.decode()


def test_anomaly_fields_are_read_only(admin_client):
    anomaly = make_anomaly(key="numerique")
    url = reverse("admin:audit_content_anomaly_change", args=[anomaly.pk])

    content = admin_client.get(url).content.decode()
    response = admin_client.post(url, {"key": "mobilite", "check_name": "other"})

    assert 'name="key"' not in content
    assert 'name="_save"' not in content
    assert response.status_code == 403
    anomaly.refresh_from_db()
    assert (anomaly.key, anomaly.check_name) == ("numerique", "fake")


def test_anomaly_cannot_be_added_nor_deleted(admin_client):
    anomaly = make_anomaly()

    add = admin_client.get(reverse("admin:audit_content_anomaly_add"))
    delete = admin_client.post(
        reverse("admin:audit_content_anomaly_delete", args=[anomaly.pk]),
        {"post": "yes"},
    )

    assert add.status_code == 403
    assert delete.status_code == 403
    assert Anomaly.objects.filter(pk=anomaly.pk).exists()


def test_dismiss_action_resolves_unresolved_anomalies_only(
    admin_client, admin_user, anomalies
):
    before = {
        name: (anomaly.resolution, anomaly.resolved_at, anomaly.resolved_by)
        for name, anomaly in anomalies.items()
    }

    response = admin_client.post(
        reverse(ANOMALY_LIST),
        {
            "action": "dismiss",
            "_selected_action": [anomaly.pk for anomaly in anomalies.values()],
        },
        follow=True,
    )

    assert response.status_code == 200
    for name, anomaly in anomalies.items():
        anomaly.refresh_from_db()
        # signalée ou non : une détection erronée peut être écartée tant que la
        # structure n'a pas répondu
        if name in ("pending", "other_check", "reported", "viewed"):
            assert anomaly.resolution == Anomaly.Resolution.DISMISSED
            assert anomaly.resolved_at is not None
            assert anomaly.resolved_by == admin_user
            assert not anomaly.is_pending
        else:
            assert (
                anomaly.resolution,
                anomaly.resolved_at,
                anomaly.resolved_by,
            ) == before[name]


def test_dismiss_action_leaves_unselected_anomalies_pending(admin_client, anomalies):
    admin_client.post(
        reverse(ANOMALY_LIST),
        {"action": "dismiss", "_selected_action": [anomalies["pending"].pk]},
    )

    anomalies["other_check"].refresh_from_db()
    assert anomalies["other_check"].is_pending


# Extractions


@pytest.fixture
def extractions():
    return {
        "informative": make_extraction(
            text_hash="a" * 64, model="model-a", ratings={"mobilite": "clear"}
        ),
        "uninformative": make_extraction(
            text_hash="b" * 64, model="model-b", informative=False
        ),
        "failed": make_extraction(
            text_hash="c" * 64, model="model-a", informative=None, error="JSON invalide"
        ),
    }


def test_extraction_list_loads(admin_client, extractions):
    response = admin_client.get(reverse(EXTRACTION_LIST))

    assert response.status_code == 200
    assert results(response) == set(extractions.values())


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        pytest.param({"model": "model-a"}, {"informative", "failed"}, id="model"),
        pytest.param({"informative__exact": "1"}, {"informative"}, id="informative"),
        pytest.param(
            {"informative__exact": "0"}, {"uninformative"}, id="uninformative"
        ),
        pytest.param({"failed": "yes"}, {"failed"}, id="error"),
        pytest.param({"failed": "no"}, {"informative", "uninformative"}, id="no-error"),
    ],
)
def test_extraction_list_filters(admin_client, extractions, query, expected):
    response = admin_client.get(reverse(EXTRACTION_LIST), query)

    assert response.status_code == 200
    assert results(response) == {extractions[name] for name in expected}


def test_extraction_is_read_only(admin_client, extractions):
    extraction = extractions["informative"]
    url = reverse(
        "admin:audit_content_thematiquesextraction_change", args=[extraction.pk]
    )

    detail = admin_client.get(url)
    change = admin_client.post(url, {"model": "other"})
    add = admin_client.get(reverse("admin:audit_content_thematiquesextraction_add"))

    assert detail.status_code == 200
    assert change.status_code == 403
    assert add.status_code == 403
    extraction.refresh_from_db()
    assert extraction.model == "model-a"


def test_extraction_detail_shows_quotes_by_category(admin_client):
    extraction = make_extraction(
        ratings={"mobilite": "clear", "numerique": "plausible", "sante": "plausible"},
        quotes=[
            {
                "category": "mobilite",
                "text": "permis de conduire",
                "found": True,
                "field": "description",
                "start": 20,
                "end": 38,
            },
            {
                "category": "mobilite",
                "text": "Atelier <mobilité>",
                "found": True,
                "field": "name",
                "start": 0,
                "end": 18,
            },
            {
                "category": "numerique",
                "text": "un ordinateur",
                "found": False,
                "field": None,
                "start": None,
                "end": None,
            },
        ],
    )

    response = admin_client.get(
        reverse(
            "admin:audit_content_thematiquesextraction_change", args=[extraction.pk]
        )
    )

    assert response.status_code == 200
    content = response.content.decode()
    # une catégorie par bloc, avec sa note, dans l'ordre des notes
    assert (
        content.index("mobilite") < content.index("numerique") < content.index("sante")
    )
    assert "clear" in content
    assert "plausible" in content
    # citations entre guillemets, avec leur provenance
    assert "« permis de conduire »" in content
    assert "dans la description" in content
    assert "dans le nom" in content
    assert "introuvable dans le texte" in content
    # une catégorie notée sans citation le dit
    assert "aucune citation" in content
    # le texte du modèle est échappé, et le JSON brut n'est plus affiché
    assert "Atelier &lt;mobilité&gt;" in content
    assert "&quot;found&quot;" not in content
    assert '"found"' not in content


def test_extraction_detail_without_rating(admin_client, extractions):
    response = admin_client.get(
        reverse(
            "admin:audit_content_thematiquesextraction_change",
            args=[extractions["uninformative"].pk],
        )
    )

    assert response.status_code == 200
    assert "aucune catégorie retenue" in response.content.decode()
