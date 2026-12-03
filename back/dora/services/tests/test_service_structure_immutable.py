"""La structure d'un service ou d'un modèle ne peut pas changer après sa création (V06)."""

import pytest

from dora.core.test_utils import (
    make_model,
    make_published_service,
    make_structure,
    make_structure_member,
    make_user,
)


@pytest.mark.parametrize(
    "endpoint,make_object",
    [("services", make_published_service), ("models", make_model)],
    ids=["service", "model"],
)
@pytest.mark.parametrize("is_staff", [False, True], ids=["member_of_both", "staff"])
def test_structure_cannot_be_changed(api_client, endpoint, make_object, is_staff):
    source = make_structure()
    target = make_structure()
    user = make_user(is_staff=is_staff)
    if not is_staff:
        # Membre non administrateur des deux structures, comme dans le rapport.
        make_structure_member(user, source)
        make_structure_member(user, target)
    obj = make_object(structure=source)
    api_client.force_authenticate(user=user)

    response = api_client.patch(
        f"/{endpoint}/{obj.slug}/", {"structure": target.slug}, format="json"
    )

    assert response.status_code == 400
    assert "structure" in response.data
    obj.refresh_from_db()
    assert obj.structure == source


def test_resending_the_current_structure_is_accepted(api_client):
    user = make_user()
    structure = make_structure(user=user)
    service = make_published_service(structure=structure)
    api_client.force_authenticate(user=user)

    response = api_client.patch(
        f"/services/{service.slug}/",
        {"structure": structure.slug, "name": "Nouveau nom"},
        format="json",
    )

    assert response.status_code == 200
    service.refresh_from_db()
    assert service.name == "Nouveau nom"
