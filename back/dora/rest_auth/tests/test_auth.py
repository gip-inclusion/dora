from unittest.mock import patch

import pytest
from django.conf import settings
from django.core.cache import cache
from model_bakery import baker
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from dora.auth_links.utils import generate_auth_code
from dora.core.constants import SIREN_FRANCE_TRAVAIL
from dora.core.models import ModerationStatus
from dora.core.test_utils import make_structure, make_structure_member, make_user
from dora.structures.models import Structure, StructureMember, StructurePutativeMember

DUMMY_SIRET = "12345678901234"


class AuthenticationTestCase(APITestCase):
    def test_user_info_query_count(self):
        user = baker.make("users.User", is_valid=True)
        Token.objects.create(user=user)

        self.client.force_authenticate(user=user)

        structure = make_structure()
        make_structure_member(user=user, structure=structure, is_admin=True)
        pending_structure = make_structure()
        baker.make(
            "StructurePutativeMember",
            user=user,
            structure=pending_structure,
            invited_by_admin=False,
        )

        service = baker.make("Service", structure=structure, is_model=False)
        baker.make("Bookmark", user=user, service=service)

        category = baker.make("ServiceCategory")
        saved_search = baker.make(
            "SavedSearch", user=user, category=category, kinds=["formation"]
        )
        saved_search.subcategories.set([baker.make("ServiceSubCategory")])
        saved_search.fees.set([baker.make("ServiceFee")])
        saved_search.location_kinds.set([baker.make("LocationKind")])
        saved_search.funding_labels.set([baker.make("FundingLabel")])

        with self.assertNumQueries(13):
            response = self.client.get("/auth/user-info/")

        self.assertEqual(response.status_code, 200)

    def test_join_structure_creates_structure(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        user = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        slug = response.data["slug"]
        structure = Structure.objects.get(slug=slug)
        self.assertEqual(structure.siret, DUMMY_SIRET)

    def test_cgu_required(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        user = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET},
        )
        self.assertEqual(response.status_code, 400)

    def test_user_can_join_structure(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        user = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        StructureMember.objects.get(structure__siret=DUMMY_SIRET, user=user)

    def test_first_user_in_structure_becomes_admin(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        user = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        member = StructureMember.objects.get(structure__siret=DUMMY_SIRET, user=user)
        self.assertTrue(member.is_admin)

    def test_following_users_in_structure_becomes_putative(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        struct = make_structure(siret=DUMMY_SIRET)
        user = baker.make("users.User", is_valid=True)
        make_structure_member(user=user, structure=struct, is_admin=True)
        user2 = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user2)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        with self.assertRaises(StructureMember.DoesNotExist):
            StructureMember.objects.get(structure__siret=DUMMY_SIRET, user=user2)
        pm = StructurePutativeMember.objects.get(
            structure__siret=DUMMY_SIRET, user=user2
        )
        self.assertFalse(pm.is_admin)
        self.assertFalse(pm.invited_by_admin)

    def test_can_only_join_a_structure_once(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        user = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            StructureMember.objects.filter(
                structure__siret=DUMMY_SIRET, user=user
            ).count(),
            1,
        )
        response2 = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response2.status_code, 200)
        self.assertEqual(
            StructureMember.objects.filter(
                structure__siret=DUMMY_SIRET, user=user
            ).count(),
            1,
        )

    def test_first_user_in_structure_changes_moderation_status(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        user = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)

        structure = Structure.objects.get(siret=response.data["siret"])
        self.assertEqual(
            structure.moderation_status, ModerationStatus.NEED_INITIAL_MODERATION
        )

    def test_first_user_invited_as_collaborator_doesnt_change_moderation_status(self):
        # Un utilisateur invité en tant que simple collaborateur ne doit pas
        # déclencher de nouvelle modération.
        baker.make("Establishment", siret=DUMMY_SIRET)
        struct = make_structure(
            siret=DUMMY_SIRET, moderation_status=ModerationStatus.VALIDATED
        )
        user = baker.make("users.User", is_valid=True)
        baker.make(
            "StructurePutativeMember",
            user=user,
            structure=struct,
            is_admin=False,
            invited_by_admin=True,
        )
        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)

        member = StructureMember.objects.get(structure__siret=DUMMY_SIRET, user=user)
        self.assertFalse(member.is_admin)

        struct.refresh_from_db()
        self.assertEqual(struct.moderation_status, ModerationStatus.VALIDATED)

    def test_following_users_in_structure_dont_changes_moderation_status(self):
        baker.make("Establishment", siret=DUMMY_SIRET)
        struct = make_structure(
            siret=DUMMY_SIRET, moderation_status=ModerationStatus.VALIDATED
        )
        user = baker.make("users.User", is_valid=True)
        make_structure_member(user=user, structure=struct, is_admin=True)
        user2 = baker.make("users.User", is_valid=True)
        self.client.force_authenticate(user=user2)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        structure = Structure.objects.get(siret=response.data["siret"])
        self.assertEqual(structure.moderation_status, ModerationStatus.VALIDATED)


TOKEN_EXCHANGE_URL = "/auth/token-exchange/"
LOGIN_STATE = "un-state"


@pytest.fixture
def token():
    user = baker.make("users.User", is_valid=True)
    token, _ = Token.objects.get_or_create(user=user)
    return token


def test_token_exchange_returns_token(api_client, token):
    code = generate_auth_code(token.key, LOGIN_STATE)

    response = api_client.post(TOKEN_EXCHANGE_URL, {"code": code, "state": LOGIN_STATE})

    assert response.status_code == 200
    assert response.data["token"] == token.key
    assert response.data["expires_in"] == settings.SESSION_COOKIE_AGE


@pytest.mark.parametrize(
    "data",
    [{}, {"state": ""}, {"state": "un-autre-state"}, {"state": ["un-state"]}],
)
def test_token_exchange_rejects_missing_or_wrong_state(api_client, token, data):
    code = generate_auth_code(token.key, LOGIN_STATE)

    response = api_client.post(
        TOKEN_EXCHANGE_URL, {"code": code, **data}, format="json"
    )
    assert response.status_code == 404

    # Le code est consommé même si le `state` ne correspond pas
    response = api_client.post(TOKEN_EXCHANGE_URL, {"code": code, "state": LOGIN_STATE})
    assert response.status_code == 404


def test_token_exchange_consumes_code(api_client, token):
    """Le code ne peut être utilisé qu'une seule fois."""
    code = generate_auth_code(token.key, LOGIN_STATE)

    api_client.post(TOKEN_EXCHANGE_URL, {"code": code, "state": LOGIN_STATE})
    response = api_client.post(TOKEN_EXCHANGE_URL, {"code": code, "state": LOGIN_STATE})

    assert response.status_code == 404


def test_token_exchange_invalid_code(api_client):
    response = api_client.post(
        TOKEN_EXCHANGE_URL, {"code": "code-inexistant", "state": LOGIN_STATE}
    )
    assert response.status_code == 404


def test_token_exchange_missing_code(api_client):
    response = api_client.post(TOKEN_EXCHANGE_URL, {})
    assert response.status_code == 400


def test_token_exchange_race_condition(api_client, token):
    """Un second appel concurrent est rejeté grâce au verrou cache.add."""
    code = generate_auth_code(token.key, LOGIN_STATE)

    # Simuler une requête concurrente qui a déjà posé le verrou
    cache.add(f"auth_code:{code}:claimed", "1", timeout=60)

    response = api_client.post(TOKEN_EXCHANGE_URL, {"code": code, "state": LOGIN_STATE})

    assert response.status_code == 404


@pytest.mark.parametrize(
    "email,expected_status",
    [
        ("agent@example.com", 403),
        ("agent@francetravail.fr", 200),
    ],
)
def test_join_france_travail_branch_without_siret(api_client, email, expected_status):
    parent = make_structure(siret=SIREN_FRANCE_TRAVAIL + "12345")
    branch = make_structure(parent=parent)
    branch.siret = None
    branch.save(update_fields=["siret"])
    user = make_user(email=email)
    api_client.force_authenticate(user=user)

    response = api_client.post(
        "/auth/join-structure/",
        {"structureSlug": branch.slug, "cguVersion": "20230805"},
    )

    assert response.status_code == expected_status
    assert StructureMember.objects.filter(user=user, structure=branch).exists() == (
        expected_status == 200
    )


def test_join_structure_locks_existing_structure(api_client):
    baker.make("Establishment", siret=DUMMY_SIRET)
    structure = make_structure(siret=DUMMY_SIRET)
    user = make_user()
    api_client.force_authenticate(user=user)

    with patch.object(
        Structure.objects,
        "select_for_update",
        wraps=Structure.objects.select_for_update,
    ) as select_for_update:
        response = api_client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )

    assert response.status_code == 200
    select_for_update.assert_called_once()
    assert StructureMember.objects.get(structure=structure, user=user).is_admin


def test_join_structure_locks_newly_created_structure(api_client):
    baker.make("Establishment", siret=DUMMY_SIRET)
    user = make_user()
    api_client.force_authenticate(user=user)

    with patch.object(
        Structure.objects,
        "select_for_update",
        wraps=Structure.objects.select_for_update,
    ) as select_for_update:
        response = api_client.post(
            "/auth/join-structure/",
            {"siret": DUMMY_SIRET, "cguVersion": "20230805"},
        )

    assert response.status_code == 200
    select_for_update.assert_called_once()
    assert StructureMember.objects.get(structure__siret=DUMMY_SIRET, user=user).is_admin
