"""Les choix personnalisés saisis en texte libre ne survivent pas à une écriture refusée (V15)."""

import pytest

from dora.core.test_utils import make_service, make_structure, make_user
from dora.services.models import Requirement, Service

CUSTOM_REQUIREMENT = "Exigence personnalisée"

ENDPOINTS = pytest.mark.parametrize("endpoint", ["services", "models"])


@ENDPOINTS
def test_custom_choice_is_rolled_back_when_creation_is_denied(api_client, endpoint):
    # Membre d'une autre structure, pour recevoir le serializer complet.
    outsider = make_user(structure=make_structure())
    target = make_structure()
    api_client.force_authenticate(user=outsider)

    response = api_client.post(
        f"/{endpoint}/",
        {
            "structure": target.slug,
            "name": "Mon service",
            "requirements": [CUSTOM_REQUIREMENT],
        },
        format="json",
    )

    assert response.status_code == 403
    assert not Requirement.objects.filter(name=CUSTOM_REQUIREMENT).exists()


@ENDPOINTS
def test_member_creates_custom_choice(api_client, endpoint):
    user = make_user()
    structure = make_structure(user=user)
    api_client.force_authenticate(user=user)

    response = api_client.post(
        f"/{endpoint}/",
        {
            "structure": structure.slug,
            "name": "Mon service",
            "requirements": [CUSTOM_REQUIREMENT],
        },
        format="json",
    )

    assert response.status_code == 201
    requirement = Requirement.objects.get(name=CUSTOM_REQUIREMENT, structure=structure)
    # Gestionnaire de base : `Service.objects` exclut les modèles.
    service = Service._base_manager.get(slug=response.data["slug"])
    assert list(service.requirements.all()) == [requirement]


def test_custom_choice_is_rolled_back_when_update_is_rejected(api_client):
    # Un tiers est refusé par `has_object_permission` avant la désérialisation :
    # on vérifie l'annulation sur un refus survenant après, dans `validate()`.
    user = make_user()
    structure = make_structure(user=user)
    other_structure = make_structure(user=user)
    service = make_service(structure=structure)
    api_client.force_authenticate(user=user)

    response = api_client.patch(
        f"/services/{service.slug}/",
        {"structure": other_structure.slug, "requirements": [CUSTOM_REQUIREMENT]},
        format="json",
    )

    assert response.status_code == 400
    assert not Requirement.objects.filter(name=CUSTOM_REQUIREMENT).exists()
