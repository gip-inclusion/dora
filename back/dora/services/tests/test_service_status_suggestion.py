"""Statut suggestion : interdit en écriture, seul statut dont la suppression est permise."""

import pytest

from dora.core.test_utils import make_service, make_structure, make_user
from dora.services.enums import ServiceStatus
from dora.services.models import Service


@pytest.fixture
def member(api_client):
    user = make_user(is_valid=True)
    api_client.force_authenticate(user=user)
    return user


@pytest.mark.parametrize(
    "status",
    [ServiceStatus.DRAFT, ServiceStatus.PUBLISHED, ServiceStatus.ARCHIVED],
)
def test_existing_service_cannot_become_a_suggestion(api_client, member, status):
    service = make_service(status=status, structure=make_structure(user=member))

    response = api_client.patch(
        f"/services/{service.slug}/", {"status": ServiceStatus.SUGGESTION}
    )

    assert response.status_code == 400
    assert "status" in response.data
    service.refresh_from_db()
    assert service.status == status


def test_service_cannot_be_created_as_a_suggestion(api_client, member):
    structure = make_structure(user=member)

    response = api_client.post(
        "/services/",
        {
            "name": "Mon service",
            "structure": structure.slug,
            "status": ServiceStatus.SUGGESTION,
        },
    )

    assert response.status_code == 400
    assert "status" in response.data
    assert not structure.services.exists()


def test_suggestion_can_still_be_updated(api_client, member):
    service = make_service(
        status=ServiceStatus.SUGGESTION, structure=make_structure(user=member)
    )

    response = api_client.patch(
        f"/services/{service.slug}/",
        {"status": ServiceStatus.SUGGESTION, "name": "Nouveau nom"},
    )

    assert response.status_code == 200
    service.refresh_from_db()
    assert service.name == "Nouveau nom"


def test_suggestion_can_be_deleted(api_client, member):
    service = make_service(
        status=ServiceStatus.SUGGESTION, structure=make_structure(user=member)
    )

    response = api_client.delete(f"/services/{service.slug}/")

    assert response.status_code == 204
    assert not Service.objects.filter(pk=service.pk).exists()
