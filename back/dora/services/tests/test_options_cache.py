import pytest
from django.core.cache.backends.locmem import LocMemCache
from model_bakery import baker

import dora.services.views
from dora.core.test_utils import make_structure, make_user
from dora.structures.models import StructureMember


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch):
    # Le cache par défaut (Redis) est partagé entre les tests et entre les exécutions
    options_cache = LocMemCache("services-options-tests", {})
    # Les instances de même nom partagent leur contenu
    options_cache.clear()
    monkeypatch.setattr(dora.services.views, "cache", options_cache)


def get_access_condition_ids(api_client):
    response = api_client.get("/services-options/")
    assert response.status_code == 200
    return [choice["value"] for choice in response.data["access_conditions"]]


def test_removed_member_no_longer_sees_private_choices(api_client):
    structure = make_structure()
    user = make_user(structure=structure)
    private_choice = baker.make("AccessCondition", structure=structure)
    api_client.force_authenticate(user=user)

    assert private_choice.id in get_access_condition_ids(api_client)

    StructureMember.objects.filter(user=user, structure=structure).delete()

    assert private_choice.id not in get_access_condition_ids(api_client)


def test_anonymous_options_are_cached(api_client, django_assert_num_queries):
    get_access_condition_ids(api_client)

    with django_assert_num_queries(0):
        get_access_condition_ids(api_client)


def test_manager_no_longer_sees_private_choices_of_structure_leaving_department(
    api_client,
):
    manager = make_user(is_manager=True, departments=["31"])
    structure = make_structure(department="31")
    private_choice = baker.make("AccessCondition", structure=structure)
    api_client.force_authenticate(user=manager)

    assert private_choice.id in get_access_condition_ids(api_client)

    structure.department = "44"
    structure.save()

    assert private_choice.id not in get_access_condition_ids(api_client)
