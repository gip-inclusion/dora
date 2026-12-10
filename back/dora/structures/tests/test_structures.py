from unittest.mock import patch

import pytest
from data_inclusion.schema.v1 import ReseauPorteur
from django.core import mail
from model_bakery import baker
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, APITestCase
from unidecode import unidecode

from dora.core.pagination import DefaultPageNumberPagination
from dora.core.test_utils import (
    make_model,
    make_service,
    make_structure,
    make_structure_member,
    make_user,
)
from dora.services.enums import ServiceStatus
from dora.structures.models import (
    Structure,
    StructureMember,
    StructurePutativeMember,
)
from dora.users.models import User

DUMMY_STRUCTURE = {
    "siret": "12345678901234",
    "typology": "FT",
    "name": "Ma structure",
    "description": "Description de la structure",
    "postal_code": "75001",
    "city": "Paris",
    "address1": "5, avenue de la République",
}


class StructureTestCase(APITestCase):
    def setUp(self):
        self.me = baker.make("users.User", is_valid=True)
        self.superuser = baker.make("users.User", is_staff=True, is_valid=True)
        self.manager = baker.make(
            "users.User", is_valid=True, is_manager=True, departments=["31"]
        )
        # Structure dont je suis administrateur
        self.my_struct = make_structure()
        make_structure_member(user=self.me, structure=self.my_struct, is_admin=True)
        # Structure dont je ne suis pas administrateur
        self.my_other_struct = make_structure(creator=None, last_editor=None)
        make_structure_member(user=self.me, structure=self.my_other_struct)

        # Structure dont je ne suis pas membre
        self.other_struct = make_structure()

        # Structure dans le departement 31 (pour tester les gestionnaires de territoire)
        self.struct_31 = make_structure(department="31")

        # Structure dans un autre departement (pour tester les gestionnaires de territoire)
        self.struct_44 = make_structure(department="44")

        self.client.force_authenticate(user=self.me)

    # Visibility
    def test_can_see_my_struct(self):
        response = self.client.get("/structures/")
        structures_ids = [s["slug"] for s in response.data["results"]]
        self.assertIn(self.my_struct.slug, structures_ids)
        self.assertIn(self.my_other_struct.slug, structures_ids)

    def test_can_see_others_struct(self):
        response = self.client.get("/structures/")
        structures_ids = [s["slug"] for s in response.data["results"]]
        self.assertIn(self.other_struct.slug, structures_ids)

    def test_cant_see_obsolete_struct(self):
        obsolete_struct = make_structure(is_obsolete=True)
        response = self.client.get(f"/structures/{obsolete_struct.slug}/")
        self.assertEqual(response.status_code, 404)

    def test_obsolete_struct_not_in_listing(self):
        obsolete_struct = make_structure(is_obsolete=True)
        make_structure_member(user=self.me, structure=obsolete_struct, is_admin=True)
        response = self.client.get("/structures/")
        structures_ids = [s["slug"] for s in response.data["results"]]
        self.assertNotIn(obsolete_struct.slug, structures_ids)

    # Modification

    def test_cannot_reactivate_obsolete_struct_without_permission(self):
        obsolete_struct = make_structure(is_obsolete=True)
        response = self.client.patch(
            f"/structures/{obsolete_struct.slug}/", {"is_obsolete": False}
        )
        self.assertEqual(response.status_code, 403)
        obsolete_struct.refresh_from_db()
        self.assertTrue(obsolete_struct.is_obsolete)

    def test_can_edit_my_administered_structures(self):
        response = self.client.patch(
            f"/structures/{self.my_struct.slug}/", {"name": "xxx"}
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structures/{self.my_struct.slug}/")
        self.assertEqual(response.data["name"], "xxx")

    def test_cant_edit_my_other_structures(self):
        response = self.client.patch(
            f"/structures/{self.my_other_struct.slug}/", {"name": "xxx"}
        )
        self.assertEqual(response.status_code, 403)

    def test_cant_edit_other_structures(self):
        response = self.client.patch(
            f"/structures/{self.other_struct.slug}/", {"name": "xxx"}
        )
        self.assertEqual(response.status_code, 403)

    def test_edit_structures_updates_last_editor(self):
        self.assertNotEqual(self.my_struct.last_editor, self.me)
        response = self.client.patch(
            f"/structures/{self.my_struct.slug}/", {"name": "xxx"}
        )
        self.assertEqual(response.status_code, 200)
        slug = response.data["slug"]
        s = Structure.objects.get(slug=slug)
        self.assertEqual(s.last_editor, self.me)

    def test_permissions_fields_ok_on_my_administered_structs(self):
        response = self.client.get(f"/structures/{self.my_struct.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["can_edit_informations"], True)
        self.assertEqual(response.data["can_view_members"], True)
        self.assertEqual(response.data["can_edit_members"], True)
        self.assertEqual(response.data["can_edit_services"], True)

    def test_permissions_fields_ok_on_my_other_structs(self):
        response = self.client.get(f"/structures/{self.my_other_struct.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["can_edit_informations"], False)
        self.assertEqual(response.data["can_view_members"], True)
        self.assertEqual(response.data["can_edit_members"], False)
        self.assertEqual(response.data["can_edit_services"], True)

    def test_permissions_fields_ok_on_others_structs(self):
        response = self.client.get(f"/structures/{self.other_struct.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["can_edit_informations"], False)
        self.assertEqual(response.data["can_view_members"], False)
        self.assertEqual(response.data["can_edit_members"], False)
        self.assertEqual(response.data["can_edit_services"], False)

    def test_update_validate_accesslibre_url_rejected(self):
        response = self.client.patch(
            f"/structures/{self.my_struct.slug}/",
            {"accesslibre_url": "https://www.youtube.com"},
        )
        self.assertEqual(
            response.data.get("accesslibre_url")[0].get("message"),
            "L’URL doit débuter par https://acceslibre.beta.gouv.fr/",
        )
        self.assertEqual(response.status_code, 400)

    def test_update_validate_accesslibre_url_accepted(self):
        slug = self.my_struct.slug
        url = "https://acceslibre.beta.gouv.fr/app/75-paris/a/restaurant/erp/breizh-cafe-marais-la-crepe-autrement/"
        response = self.client.patch(f"/structures/{slug}/", {"accesslibre_url": url})

        self.assertEqual(response.status_code, 200)
        self.my_struct.refresh_from_db()

        response = self.client.get(f"/structures/{slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["accesslibre_url"], url)

    def test_update_validate_opening_hours_rejected(self):
        response = self.client.patch(
            f"/structures/{self.my_struct.slug}/",
            {"opening_hours": "xxx"},
        )
        self.assertEqual(
            response.data.get("opening_hours")[0].get("message"),
            "Le format des horaires d’ouverture est incorrect",
        )
        self.assertEqual(response.status_code, 400)

    def test_update_validate_opening_hours_accepted(self):
        slug = self.my_struct.slug
        opening_hours = "Mo-Fr 09:00-12:00,14:00-18:30; Sa 08:30-12:00"
        response = self.client.patch(
            f"/structures/{slug}/", {"opening_hours": opening_hours}
        )

        self.assertEqual(response.status_code, 200)
        self.my_struct.refresh_from_db()

        response = self.client.get(f"/structures/{slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["opening_hours"], opening_hours)

    # Models can_user_edit

    def test_user_can_see_and_edit_models_of_own_structure(self):
        cases = [
            (self.me, True),
            (self.superuser, True),
            (self.manager, True),
        ]

        own_struct = make_structure(department="31")
        make_structure_member(user=self.me, structure=own_struct)
        make_model(structure=own_struct)
        for user, can_edit in cases:
            with self.subTest(user=user):
                self.client.force_authenticate(user=user)
                response = self.client.get(f"/structures/{own_struct.slug}/")
                self.assertEqual(response.status_code, 200)
                models = response.data["models"]
                self.assertEqual(len(models), 1)
                self.assertEqual(models[0]["can_user_edit"], can_edit)

    def test_user_can_see_but_not_edit_model_when_not_structure_member(self):
        """
        Le staff et les GTs (quand la structure est dans leur département) peuvent modifier les structures)
        """
        cases = [
            (self.me, False),
            (self.superuser, True),
            (self.manager, True),
        ]
        make_model(structure=self.struct_31)

        for user, can_edit in cases:
            with self.subTest(user=user):
                self.client.force_authenticate(user=user)
                response = self.client.get(f"/structures/{self.struct_31.slug}/")
                self.assertEqual(response.status_code, 200)
                models = response.data["models"]
                self.assertEqual(len(models), 1)
                self.assertEqual(models[0]["can_user_edit"], can_edit)

    def test_user_can_see_models_of_parent_structure_but_cannot_edit_when_not_member_of_parent(
        self,
    ):
        cases = [
            (self.me, False),
            (self.superuser, True),
            (self.manager, True),
        ]
        parent_struct = make_structure(department="31")
        child_struct = make_structure(parent=parent_struct)
        make_structure_member(user=self.me, structure=child_struct)
        parent_model = make_model(structure=parent_struct)

        for user, can_edit in cases:
            with self.subTest(user=user):
                self.client.force_authenticate(user=user)
                response = self.client.get(f"/structures/{child_struct.slug}/")
                self.assertEqual(response.status_code, 200)
                models = response.data["models"]
                self.assertEqual(len(models), 1)
                self.assertEqual(parent_model.slug, models[0]["slug"])
                self.assertEqual(models[0]["can_user_edit"], can_edit)

    def test_user_can_edit_parent_structure_models_when_member_of_parent(self):
        cases = [
            (self.me, True),
            (self.superuser, True),
            (self.manager, True),
        ]
        parent_struct = make_structure(department="31")
        child_struct = make_structure(parent=parent_struct)
        make_structure_member(user=self.me, structure=child_struct)
        make_structure_member(user=self.me, structure=parent_struct)
        make_model(structure=parent_struct)

        for user, can_edit in cases:
            with self.subTest(user=user):
                self.client.force_authenticate(user=user)
                response = self.client.get(f"/structures/{child_struct.slug}/")
                self.assertEqual(response.status_code, 200)
                models = response.data["models"]
                parent_models = [
                    m for m in models if m["structure"] == parent_struct.slug
                ]
                self.assertEqual(len(parent_models), 1)
                self.assertEqual(parent_models[0]["can_user_edit"], can_edit)

    # Superuser

    def test_superuser_can_sees_everything(self):
        self.client.force_authenticate(user=self.superuser)
        response = self.client.get("/structures/")
        services_ids = [s["slug"] for s in response.data["results"]]
        self.assertIn(self.my_struct.slug, services_ids)
        self.assertIn(self.my_other_struct.slug, services_ids)
        self.assertIn(self.other_struct.slug, services_ids)

    def test_superuser_can_edit_everything(self):
        self.client.force_authenticate(user=self.superuser)
        response = self.client.patch(
            f"/structures/{self.my_struct.slug}/", {"name": "xxx"}
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structures/{self.my_struct.slug}/")
        self.assertEqual(response.data["name"], "xxx")

    def test_manager_can_edit_everything_in_its_dept(self):
        self.client.force_authenticate(user=self.manager)
        response = self.client.patch(
            f"/structures/{self.struct_31.slug}/", {"name": "xxx"}
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structures/{self.struct_31.slug}/")
        self.assertEqual(response.data["name"], "xxx")

    def test_manager_cant_edit_outside_its_dept(self):
        self.client.force_authenticate(user=self.manager)
        response = self.client.patch(
            f"/structures/{self.struct_44.slug}/", {"name": "xxx"}
        )
        self.assertEqual(response.status_code, 403)

    def test_permissions_fields_ok_for_superuser(self):
        self.client.force_authenticate(user=self.superuser)
        response = self.client.get(f"/structures/{self.other_struct.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["can_edit_informations"], True)
        self.assertEqual(response.data["can_view_members"], True)
        self.assertEqual(response.data["can_edit_members"], True)
        self.assertEqual(response.data["can_edit_services"], True)

    def test_permissions_fields_ok_for_anonymous_user(self):
        self.client.force_authenticate(user=None)
        response = self.client.get(f"/structures/{self.my_struct.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["can_edit_informations"], False)
        self.assertEqual(response.data["can_view_members"], False)
        self.assertEqual(response.data["can_edit_members"], False)
        self.assertEqual(response.data["can_edit_services"], False)

    def test_permissions_fields_ok_manager_inside_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        response = self.client.get(f"/structures/{self.struct_31.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["can_edit_informations"], True)
        self.assertEqual(response.data["can_view_members"], True)
        self.assertEqual(response.data["can_edit_members"], True)
        self.assertEqual(response.data["can_edit_services"], True)

    def test_permissions_fields_ok_manager_outside_its_depts(self):
        self.client.force_authenticate(user=None)
        response = self.client.get(f"/structures/{self.struct_44.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["can_edit_informations"], False)
        self.assertEqual(response.data["can_view_members"], False)
        self.assertEqual(response.data["can_edit_members"], False)
        self.assertEqual(response.data["can_edit_services"], False)

    # Deleting

    def test_cant_delete_structure(self):
        response = self.client.delete(
            f"/structures/{self.my_struct.slug}/",
        )
        self.assertEqual(response.status_code, 403)

    # get_my_services
    def test_filter_my_services_only(self):
        response = self.client.get("/structures/?managed=1")
        services_ids = [s["slug"] for s in response.data["results"]]
        self.assertIn(self.my_struct.slug, services_ids)
        self.assertIn(self.my_other_struct.slug, services_ids)
        self.assertNotIn(self.other_struct.slug, services_ids)


class StructureSiteMapTestCase(APITestCase):
    def test_structures_wo_published_services_are_not_listed(self):
        st = make_structure()
        make_service(structure=st, status=ServiceStatus.DRAFT)
        make_service(structure=st, status=ServiceStatus.ARCHIVED)

        response = self.client.get("/structures/?active=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 0)

    def test_structures_w_published_services_are_listed(self):
        st = make_structure(user=make_user())
        make_service(structure=st, status=ServiceStatus.DRAFT)
        make_service(structure=st, status=ServiceStatus.PUBLISHED)

        response = self.client.get("/structures/?active=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 1)


class StructureMemberTestCase(APITestCase):
    def setUp(self):
        self.me = baker.make("users.User", is_valid=True)
        self.user1 = baker.make("users.User", is_valid=True)
        self.user2 = baker.make("users.User", is_valid=True)
        self.my_other_struct_user = baker.make("users.User", is_valid=True)
        self.another_struct_user = baker.make("users.User", is_valid=True)
        self.unaccepted_admin = baker.make("users.User", is_valid=True)
        self.superuser = baker.make("users.User", is_staff=True, is_valid=True)
        self.manager = baker.make(
            "users.User", is_manager=True, is_valid=True, departments=["31"]
        )
        self.other_struct31_user = baker.make(
            "users.User",
            is_valid=True,
        )
        self.my_struct = make_structure()
        make_structure_member(user=self.me, structure=self.my_struct, is_admin=True)
        make_structure_member(user=self.user1, structure=self.my_struct, is_admin=True)
        make_structure_member(user=self.user2, structure=self.my_struct, is_admin=False)

        self.my_other_struct = make_structure(creator=None, last_editor=None)
        make_structure_member(
            user=self.me, structure=self.my_other_struct, is_admin=True
        )
        make_structure_member(
            user=self.my_other_struct_user, structure=self.my_other_struct
        )

        self.other_struct = make_structure()
        make_structure_member(
            user=self.another_struct_user, structure=self.other_struct, is_admin=True
        )

        # Structure dans le departement 31 (pour tester les gestionnaires de territoire)
        self.struct_31 = make_structure(department="31")
        make_structure_member(user=self.me, structure=self.struct_31, is_admin=True)
        make_structure_member(
            user=self.other_struct31_user, structure=self.struct_31, is_admin=False
        )

        self.struct_31_2 = make_structure(department="31")

        # Structure dans un autre departement (pour tester les gestionnaires de territoire)
        self.struct_44 = make_structure(department="44")
        make_structure_member(user=self.me, structure=self.struct_44, is_admin=True)

    # Visibility lists

    def test_get_request_without_struct_empty(self):
        self.client.force_authenticate(user=self.me)
        response = self.client.get("/structure-members/")
        self.assertEqual(response.status_code, 400)

    def test_admin_user_can_see_structure_members(self):
        self.client.force_authenticate(user=self.me)
        response = self.client.get(
            f"/structure-members/?structure={self.my_struct.slug}"
        )
        self.assertEqual(response.status_code, 200)
        emails = [m["user"]["email"] for m in response.data]
        self.assertIn(self.me.email, emails)
        self.assertIn(self.user1.email, emails)
        self.assertIn(self.user2.email, emails)

    def test_manager_can_see_structure_members_in_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        response = self.client.get(
            f"/structure-members/?structure={self.struct_31.slug}"
        )
        self.assertEqual(response.status_code, 200)
        emails = [m["user"]["email"] for m in response.data]
        self.assertIn(self.me.email, emails)

    def test_manager_cant_see_structure_members_outside_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        response = self.client.get(
            f"/structure-members/?structure={self.struct_44.slug}"
        )
        self.assertEqual(response.status_code, 403)

    def test_unaccepted_admin_user_cant_see_structure_members(self):
        self.client.force_authenticate(user=self.unaccepted_admin)
        response = self.client.get(
            f"/structure-members/?structure={self.my_struct.slug}"
        )
        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_cant_see_structure_members(self):
        response = self.client.get(
            f"/structure-members/?structure={self.my_struct.slug}"
        )
        self.assertEqual(response.status_code, 401)

    def test_standard_user_can_see_structure_members(self):
        self.client.force_authenticate(user=self.user2)
        response = self.client.get(
            f"/structure-members/?structure={self.my_struct.slug}"
        )
        self.assertEqual(response.status_code, 200)
        emails = [m["user"]["email"] for m in response.data]
        self.assertIn(self.me.email, emails)
        self.assertIn(self.user1.email, emails)
        self.assertIn(self.user2.email, emails)

    def test_super_user_can_see_structure_members(self):
        self.client.force_authenticate(user=self.superuser)
        response = self.client.get(
            f"/structure-members/?structure={self.my_struct.slug}"
        )
        self.assertEqual(response.status_code, 200)
        emails = [m["user"]["email"] for m in response.data]
        self.assertIn(self.me.email, emails)
        self.assertIn(self.user1.email, emails)
        self.assertIn(self.user2.email, emails)

    # Visibility instance

    def test_admin_user_can_see_structure_member(self):
        self.client.force_authenticate(user=self.me)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)

    def test_manager_can_see_structure_member_in_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        member = self.me.membership.get(structure=self.struct_31)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)

    def test_manager_cant_see_structure_member_outside_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        member = self.me.membership.get(structure=self.struct_44)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 404)

    def test_unaccepted_admin_user_cant_see_structure_member(self):
        self.client.force_authenticate(user=self.unaccepted_admin)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 404)

    def test_anonymous_user_cant_see_structure_member(self):
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 401)

    def test_standard_user_can_see_structure_member(self):
        self.client.force_authenticate(user=self.user2)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)

    def test_super_user_can_see_structure_member(self):
        self.client.force_authenticate(user=self.superuser)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)

    # Edition

    def test_admin_user_can_change_structure_members(self):
        self.client.force_authenticate(user=self.me)
        member = self.user2.membership.get(structure=self.my_struct)
        self.assertFalse(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": True},
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["is_admin"], True)

    def test_manager_can_change_structure_members_in_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        member = self.other_struct31_user.membership.get(structure=self.struct_31)
        self.assertFalse(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": True},
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["is_admin"], True)

    def test_manager_cant_change_structure_members_outside_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        member = self.struct_44.membership.get(structure=self.struct_44)
        self.assertTrue(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False},
        )
        self.assertEqual(response.status_code, 404)

    def test_unaccepted_admin_user_cant_change_structure_members(self):
        self.client.force_authenticate(user=self.unaccepted_admin)
        member = self.user1.membership.get(structure=self.my_struct)
        self.assertTrue(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False},
        )
        self.assertEqual(response.status_code, 404)

    def test_cant_change_email(self):
        self.client.force_authenticate(user=self.me)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"user": {"email": "FOO@BAR.BUZ"}},
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data["user"]["email"], "FOO@BAR.BUZ")

    def test_cant_change_name(self):
        self.client.force_authenticate(user=self.me)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"user": {"last_name": "FOO", "first_name": "FIZ"}},
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data["user"]["last_name"], "FOO")
        self.assertNotEqual(response.data["user"]["first_name"], "FIZ")

    def test_anonymous_user_cant_change_structure_members(self):
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False, "user": {"last_name": "FOO", "email": "FOO@BAR.BUZ"}},
        )
        self.assertEqual(response.status_code, 401)

    def test_standard_user_cant_change_structure_members(self):
        self.client.force_authenticate(user=self.user2)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False, "user": {"last_name": "FOO", "email": "FOO@BAR.BUZ"}},
        )
        self.assertEqual(response.status_code, 403)

    def test_standard_user_cant_gain_admin_privilege(self):
        self.client.force_authenticate(user=self.user2)
        member = self.user2.membership.get(structure=self.my_struct)
        self.assertFalse(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": True},
        )
        self.assertEqual(response.status_code, 403)

    def test_super_user_can_change_structure_members(self):
        self.client.force_authenticate(user=self.superuser)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False, "user": {"last_name": "FOO", "email": "FOO@BAR.BUZ"}},
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["is_admin"], False)
        self.assertNotEqual(response.data["user"]["last_name"], "FOO")
        self.assertNotEqual(response.data["user"]["email"], "FOO@BAR.BUZ")

    # Deletion

    def test_admin_user_can_delete_structure_members(self):
        self.client.force_authenticate(user=self.me)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.delete(
            f"/structure-members/{member.id}/",
        )
        self.assertEqual(response.status_code, 204)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 404)

    def test_manager_can_delete_structure_members_in_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        member = self.me.membership.get(structure=self.struct_31)
        response = self.client.delete(
            f"/structure-members/{member.id}/",
        )
        self.assertEqual(response.status_code, 204)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 404)

    def test_manager_cant_delete_structure_members_outside_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        member = self.me.membership.get(structure=self.struct_44)
        response = self.client.delete(
            f"/structure-members/{member.id}/",
        )
        self.assertEqual(response.status_code, 404)

    def test_unaccepted_admin_user_cant_delete_structure_members(self):
        self.client.force_authenticate(user=self.unaccepted_admin)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.delete(
            f"/structure-members/{member.id}/",
        )
        self.assertEqual(response.status_code, 404)

    def test_anonymous_user_cant_delete_structure_members(self):
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.delete(
            f"/structure-members/{member.id}/",
        )
        self.assertEqual(response.status_code, 401)

    def test_standard_user_cant_delete_structure_members(self):
        self.client.force_authenticate(user=self.user2)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.delete(
            f"/structure-members/{member.id}/",
        )
        self.assertEqual(response.status_code, 403)

    def test_super_user_can_delete_structure_members(self):
        self.client.force_authenticate(user=self.superuser)
        member = self.user1.membership.get(structure=self.my_struct)
        response = self.client.delete(
            f"/structure-members/{member.id}/",
        )
        self.assertEqual(response.status_code, 204)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 404)

    # Creation
    def test_post_request_without_struct_empty(self):
        self.client.force_authenticate(user=self.me)
        response = self.client.post(
            "/structure-members/",
            {"user": {"last_name": "FOO", "email": "FOO@BAR.BUZ"}},
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_user_can_invite_new_user(self):
        self.client.force_authenticate(user=self.me)

        response = self.client.post(
            f"/structure-putative-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "first_name": "FIZZ",
                    "email": "FOO@BAR.BUZ",
                },
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["is_admin"], False)
        self.assertEqual(response.data["user"]["first_name"], "FIZZ")
        self.assertEqual(response.data["user"]["last_name"], "FOO")
        self.assertEqual(response.data["user"]["email"], "foo@bar.buz")

    def test_manager_can_invite_new_user_in_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        struct_31 = make_structure(department="31")

        response = self.client.post(
            f"/structure-putative-members/?structure={struct_31.slug}",
            {
                "is_admin": True,
                "user": {
                    "last_name": "FOO",
                    "first_name": "FIZZ",
                    "email": "FOO@BAR.BUZ",
                },
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["is_admin"], True)
        self.assertEqual(response.data["user"]["first_name"], "FIZZ")
        self.assertEqual(response.data["user"]["last_name"], "FOO")
        self.assertEqual(response.data["user"]["email"], "foo@bar.buz")

    def test_manager_can_invite_non_admin_in_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        struct_31 = make_structure(department="31")

        response = self.client.post(
            f"/structure-putative-members/?structure={struct_31.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "first_name": "FIZZ",
                    "email": "FOO@BAR.BUZ",
                },
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["is_admin"], False)
        self.assertEqual(response.data["user"]["first_name"], "FIZZ")
        self.assertEqual(response.data["user"]["last_name"], "FOO")
        self.assertEqual(response.data["user"]["email"], "foo@bar.buz")

    def test_manager_can_invite_once_theres_an_admin(self):
        self.client.force_authenticate(user=self.manager)
        struct_31 = make_structure(department="31")
        make_structure_member(user=make_user(), structure=self.struct_31, is_admin=True)

        response = self.client.post(
            f"/structure-putative-members/?structure={struct_31.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "first_name": "FIZZ",
                    "email": "FOO@BAR.BUZ",
                },
            },
        )
        self.assertEqual(response.status_code, 201)

    def test_manager_cant_invite_outside_its_depts(self):
        self.client.force_authenticate(user=self.manager)
        struct_44 = make_structure(department="44")

        response = self.client.post(
            f"/structure-putative-members/?structure={struct_44.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "first_name": "FIZZ",
                    "email": "FOO@BAR.BUZ",
                },
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_unaccepted_admin_user_cant_invite_new_user(self):
        self.client.force_authenticate(user=self.unaccepted_admin)

        response = self.client.post(
            f"/structure-putative-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "first_name": "FIZZ",
                    "email": "FOO@BAR.BUZ",
                },
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            StructurePutativeMember.objects.filter(
                structure=self.my_struct, user__email="FOO@BAR.BUZ"
            ).exists()
        )

    def test_admin_user_cant_force_validation(self):
        self.client.force_authenticate(user=self.me)

        response = self.client.post(
            f"/structure-putative-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {"last_name": "FOO", "email": "FOO@BAR.BUZ"},
            },
        )
        self.assertEqual(response.status_code, 201)
        member = response.data["id"]
        response = self.client.get(f"/structure-members/{member}/")
        self.assertEqual(response.status_code, 404)

    def test_admin_user_can_invite_existing_user(self):
        self.client.force_authenticate(user=self.me)

        response = self.client.post(
            f"/structure-putative-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "email": f"{self.another_struct_user.email}",
                },
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["is_admin"], False)
        self.assertNotEqual(response.data["user"]["last_name"], "FOO")
        self.assertEqual(response.data["user"]["email"], self.another_struct_user.email)
        self.assertEqual(len(mail.outbox), 1)

    def test_unaccepted_admin_user_cant_invite_existing_user(self):
        self.client.force_authenticate(user=self.unaccepted_admin)

        response = self.client.post(
            f"/structure-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "email": f"{self.another_struct_user.email}",
                },
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            StructureMember.objects.filter(
                structure=self.my_struct, user__email="FOO@BAR.BUZ"
            ).exists()
        )

    def test_admin_user_cannot_reinvite_valid_member(self):
        self.client.force_authenticate(user=self.me)
        response = self.client.post(
            f"/structure-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "email": f"{self.user2.email}",
                },
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_cant_invite_structure_members(self):
        response = self.client.post(
            f"/structure-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "email": f"{self.another_struct_user.email}",
                },
            },
        )
        self.assertEqual(response.status_code, 401)

    def test_standard_user_cant_invite_structure_members(self):
        self.client.force_authenticate(user=self.user2)
        response = self.client.post(
            f"/structure-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "email": f"{self.another_struct_user.email}",
                },
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_super_user_can_invite_structure_members(self):
        self.client.force_authenticate(user=self.superuser)
        response = self.client.post(
            f"/structure-putative-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "email": f"{self.another_struct_user.email}",
                },
            },
        )
        self.assertEqual(response.status_code, 201)
        member = response.data["id"]
        response = self.client.get(f"/structure-putative-members/{member}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["is_admin"], False)
        self.assertNotEqual(response.data["user"]["last_name"], "FOO")
        self.assertEqual(response.data["user"]["email"], self.another_struct_user.email)
        self.assertEqual(len(mail.outbox), 1)

    def test_admin_can_resend_invite_to_user(self):
        self.client.force_authenticate(user=self.me)
        user = baker.make("users.User", is_valid=True)
        pm = StructurePutativeMember.objects.create(
            user=user, structure=self.my_struct, invited_by_admin=True
        )
        response = self.client.post(
            f"/structure-putative-members/{pm.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            "[LOCAL] [DORA] Votre invitation sur DORA", mail.outbox[0].subject
        )

    def test_manager_can_resend_invite(self):
        self.client.force_authenticate(user=self.manager)
        struct_31 = make_structure(department="31")
        user = baker.make("users.User", is_valid=True)
        pm = StructurePutativeMember.objects.create(
            user=user, structure=struct_31, invited_by_admin=True
        )
        response = self.client.post(
            f"/structure-putative-members/{pm.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            "[LOCAL] [DORA] Votre invitation sur DORA", mail.outbox[0].subject
        )

    def test_admin_cant_resend_invite_to_valid_member(self):
        self.client.force_authenticate(user=self.me)
        user = baker.make("users.User", is_valid=True)
        make_structure_member(user=user, structure=self.my_struct)
        member = user.membership.get(structure=self.my_struct)

        response = self.client.post(
            f"/structure-members/{member.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(len(mail.outbox), 0)
        response = self.client.post(
            f"/structure-putative-members/{member.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(len(mail.outbox), 0)

    def test_admin_can_resend_invite_to_valid_user_with_no_pw_set(self):
        self.client.force_authenticate(user=self.me)
        user = baker.make("users.User", is_valid=True)
        user.set_unusable_password()
        user.save()
        pm = StructurePutativeMember.objects.create(
            user=user, structure=self.my_struct, invited_by_admin=True
        )
        response = self.client.post(
            f"/structure-putative-members/{pm.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            "[LOCAL] [DORA] Votre invitation sur DORA", mail.outbox[0].subject
        )

    def test_admin_cant_resend_invite_to_user_to_other_struct(self):
        self.client.force_authenticate(user=self.me)
        user = baker.make("users.User", is_valid=True)
        pm = StructurePutativeMember.objects.create(
            user=user, structure=self.other_struct, invited_by_admin=True
        )
        response = self.client.post(
            f"/structure-putative-members/{pm.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(mail.outbox), 0)

    def test_anonymous_cant_resend_invite_to_user(self):
        user = baker.make("users.User", is_valid=True)
        pm = StructurePutativeMember.objects.create(
            user=user, structure=self.my_struct, invited_by_admin=True
        )
        response = self.client.post(
            f"/structure-putative-members/{pm.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(len(mail.outbox), 0)

    def test_standard_user_cant_resend_invite_to_user(self):
        self.client.force_authenticate(user=self.user2)
        user = baker.make("users.User", is_valid=True)
        pm = StructurePutativeMember.objects.create(
            user=user, structure=self.my_struct, invited_by_admin=True
        )
        response = self.client.post(
            f"/structure-putative-members/{pm.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(mail.outbox), 0)

    def test_superuser_can_resend_invite_to_user(self):
        self.client.force_authenticate(user=self.superuser)
        user = baker.make("users.User", is_valid=True)
        pm = StructurePutativeMember.objects.create(
            user=user, structure=self.my_struct, invited_by_admin=True
        )
        response = self.client.post(
            f"/structure-putative-members/{pm.id}/resend-invite/",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            "[LOCAL] [DORA] Votre invitation sur DORA", mail.outbox[0].subject
        )

    def test_admin_user_can_remove_its_admin_privilege(self):
        self.client.force_authenticate(user=self.me)
        member = self.me.membership.get(structure=self.my_struct)
        self.assertTrue(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False},
        )
        self.assertEqual(response.status_code, 200)
        member.refresh_from_db()
        self.assertFalse(member.is_admin)

    # Fail safes
    def test_super_user_can_remove_last_admin(self):
        self.client.force_authenticate(user=self.superuser)
        member = self.me.membership.get(structure=self.my_other_struct)
        self.assertTrue(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False},
        )
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["is_admin"], False)

    def test_admin_user_cant_remove_its_admin_privilege_if_last_admin(self):
        self.client.force_authenticate(user=self.me)
        member = self.me.membership.get(structure=self.my_other_struct)
        self.assertTrue(member.is_admin)
        response = self.client.patch(
            f"/structure-members/{member.id}/",
            {"is_admin": False},
        )
        self.assertEqual(response.status_code, 403)
        response = self.client.get(f"/structure-members/{member.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["is_admin"], True)

    def test_user_can_accept_invitation(self):
        # Invitation
        admin = baker.make("users.User", is_valid=True)
        structure = make_structure()
        baker.make("Establishment", siret=structure.siret)
        make_structure_member(user=admin, structure=structure, is_admin=True)

        self.client.force_authenticate(user=admin)
        response = self.client.post(
            f"/structure-putative-members/?structure={structure.slug}",
            {
                "is_admin": False,
                "user": {
                    "email": "FOO@BAR.BUZ",
                },
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)
        self.client.force_authenticate(user=None)
        pm = StructurePutativeMember.objects.get(pk=response.data["id"])
        mail.outbox = []

        # Acceptation
        self.client.force_authenticate(user=pm.user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": structure.siret, "cguVersion": "20230805"},
        )
        with self.assertRaises(StructurePutativeMember.DoesNotExist):
            StructurePutativeMember.objects.get(pk=pm.pk)
        member = StructureMember.objects.get(structure=structure, user=pm.user)
        self.assertFalse(member.is_admin)

    def test_admin_notified_when_invitation_accepted(self):
        baker.make("Establishment", siret=self.my_struct.siret)

        # Invitation
        self.client.force_authenticate(user=self.me)
        response = self.client.post(
            f"/structure-putative-members/?structure={self.my_struct.slug}",
            {
                "is_admin": False,
                "user": {
                    "last_name": "FOO",
                    "email": f"{self.another_struct_user.email}",
                },
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)

        # Reset
        mail.outbox = []

        # Acceptation
        self.client.force_authenticate(user=self.another_struct_user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": self.my_struct.siret, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(mail.outbox), 0)
        self.assertEqual("[LOCAL] [DORA] Invitation acceptée", mail.outbox[0].subject)
        self.assertIn(self.another_struct_user.email, mail.outbox[0].body)

    def test_admin_notified_when_new_user_request_access(self):
        baker.make("Establishment", siret=self.my_struct.siret)
        user = baker.make("users.User", is_valid=True)

        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/auth/join-structure/",
            {"siret": self.my_struct.siret, "cguVersion": "20230805"},
        )
        self.assertEqual(response.status_code, 200)
        StructurePutativeMember.objects.get(
            structure__siret=self.my_struct.siret, user=user
        )
        self.assertGreater(len(mail.outbox), 0)
        self.assertEqual(
            "[LOCAL] [DORA] Demande d’accès à votre structure", mail.outbox[0].subject
        )
        self.assertIn(self.my_struct.slug, mail.outbox[0].body)


# Tests au format pytest


def test_options_list_reseaux_porteurs(api_client):
    response = api_client.get("/structures-options", follow=True)
    data = response.json()

    assert set(data) == {"reseauxPorteurs", "sources"}
    assert {option["value"] for option in data["reseauxPorteurs"]} == {
        r.value for r in ReseauPorteur
    }
    assert {
        "value": ReseauPorteur.MOBIN.value,
        "label": ReseauPorteur.MOBIN.label,
    } in data["reseauxPorteurs"]


def test_options_sort_reseaux_porteurs_ignoring_accents(api_client):
    response = api_client.get("/structures-options", follow=True)
    labels = [option["label"] for option in response.json()["reseauxPorteurs"]]

    assert labels == sorted(labels, key=lambda label: unidecode(label).casefold())
    assert labels.index(
        ReseauPorteur.ECOLES_DE_LA_DEUXIEME_CHANCE.label
    ) < labels.index(ReseauPorteur.MOBIN.label)


@pytest.fixture
def structure_admin_client(api_client):
    structure = make_structure()
    user = make_user()
    make_structure_member(user=user, structure=structure, is_admin=True)
    api_client.force_authenticate(user=user)
    return api_client, structure


@pytest.mark.parametrize("is_staff", [False, True])
def test_cant_add_structure(api_client, is_staff):
    api_client.force_authenticate(user=make_user(is_staff=is_staff))

    response = api_client.post("/structures/", DUMMY_STRUCTURE)

    assert response.status_code == 405
    assert not Structure.objects.filter(siret=DUMMY_STRUCTURE["siret"]).exists()


def test_update_ignores_siret(structure_admin_client):
    client, structure = structure_admin_client
    old_siret = structure.siret

    response = client.patch(
        f"/structures/{structure.slug}/",
        {"siret": "12345678901234", "name": "Nouveau nom"},
        format="json",
    )

    assert response.status_code == 200
    structure.refresh_from_db()
    assert structure.siret == old_siret
    assert structure.name == "Nouveau nom"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(
            ["mission-locale", "france-travail", "mission-locale"],
            ["france-travail", "mission-locale"],
            id="sorted_and_deduplicated",
        ),
        pytest.param([], None, id="empty"),
    ],
)
def test_update_reseaux_porteurs(structure_admin_client, value, expected):
    client, structure = structure_admin_client

    response = client.patch(
        f"/structures/{structure.slug}/",
        {"reseaux_porteurs": value},
        format="json",
    )

    assert response.status_code == 200
    assert response.data["reseaux_porteurs"] == (expected or [])
    structure.refresh_from_db()
    assert structure.reseaux_porteurs == expected


@pytest.mark.parametrize("is_obsolete", [True, False])
def test_structure_admin_cannot_change_is_obsolete(api_client, is_obsolete):
    structure = make_structure(is_obsolete=not is_obsolete)
    user = make_user()
    make_structure_member(user=user, structure=structure, is_admin=True)
    api_client.force_authenticate(user=user)

    response = api_client.patch(
        f"/structures/{structure.slug}/", {"is_obsolete": is_obsolete}, format="json"
    )

    assert response.status_code == 403
    structure.refresh_from_db()
    assert structure.is_obsolete is not is_obsolete


def test_structure_admin_can_send_unchanged_is_obsolete(structure_admin_client):
    client, structure = structure_admin_client

    response = client.patch(
        f"/structures/{structure.slug}/",
        {"is_obsolete": False, "name": "Nouveau nom"},
        format="json",
    )

    assert response.status_code == 200
    structure.refresh_from_db()
    assert structure.name == "Nouveau nom"
    assert not structure.is_obsolete


@pytest.mark.parametrize(
    "user_kwargs",
    [
        pytest.param({"is_staff": True}, id="staff"),
        pytest.param({"is_manager": True, "departments": ["31"]}, id="manager"),
    ],
)
@pytest.mark.parametrize("is_obsolete", [True, False])
def test_moderator_can_change_is_obsolete(api_client, user_kwargs, is_obsolete):
    structure = make_structure(department="31", is_obsolete=not is_obsolete)
    api_client.force_authenticate(user=make_user(**user_kwargs))

    response = api_client.patch(
        f"/structures/{structure.slug}/", {"is_obsolete": is_obsolete}, format="json"
    )

    assert response.status_code == 200
    structure.refresh_from_db()
    assert structure.is_obsolete is is_obsolete


def test_update_reseaux_porteurs_rejects_unknown_value(structure_admin_client):
    client, structure = structure_admin_client

    response = client.patch(
        f"/structures/{structure.slug}/",
        {"reseaux_porteurs": ["pas-un-reseau"]},
        format="json",
    )

    assert response.status_code == 400
    assert "reseaux_porteurs" in response.data


def test_legacy_label_fields_are_read_only(structure_admin_client):
    client, structure = structure_admin_client
    structure.typology = "ASSO"
    structure.other_labels = ["Label local"]
    structure.save()

    response = client.patch(
        f"/structures/{structure.slug}/",
        {
            "typology": "FT",
            "national_labels": ["france-travail"],
            "other_labels": ["Label régional"],
        },
        format="json",
    )

    assert response.status_code == 200
    structure.refresh_from_db()
    assert structure.typology == "ASSO"
    assert not structure.national_labels.exists()
    assert structure.other_labels == ["Label local"]


@pytest.mark.parametrize(
    ("name", "expected_status"),
    [
        pytest.param("ab", 400, id="too_short"),
        pytest.param("a" * 3, 200, id="min_length"),
        pytest.param("a" * 150, 200, id="max_length"),
        pytest.param("a" * 151, 400, id="too_long"),
    ],
)
def test_update_name_length(structure_admin_client, name, expected_status):
    client, structure = structure_admin_client

    response = client.patch(
        f"/structures/{structure.slug}/", {"name": name}, format="json"
    )

    assert response.status_code == expected_status


def test_update_opening_hours_rejects_incomplete_input(structure_admin_client):
    # marqueur posé par le formulaire tant que la saisie n'est pas terminée
    client, structure = structure_admin_client

    response = client.patch(
        f"/structures/{structure.slug}/",
        {"opening_hours": "Mo-Fr ##INVALID##"},
        format="json",
    )

    assert response.status_code == 400
    assert "opening_hours" in response.data


def test_update_description(structure_admin_client):
    client, structure = structure_admin_client

    response = client.patch(
        f"/structures/{structure.slug}/",
        {"description": "Notre accompagnement à la mobilité."},
        format="json",
    )

    assert response.status_code == 200
    assert response.data["description"] == "Notre accompagnement à la mobilité."
    structure.refresh_from_db()
    assert structure.description == "Notre accompagnement à la mobilité."


def test_short_description_is_derived_from_description(structure_admin_client):
    client, structure = structure_admin_client
    structure.description = "## Notre offre\n\nUn **accompagnement** à la mobilité."
    structure.save()

    response = client.get(f"/structures/{structure.slug}/")

    assert response.status_code == 200
    assert (
        response.data["short_description"]
        == "Notre offre Un accompagnement à la mobilité."
    )


class TestStructurePutativeMember:
    """Endpoints /structure-putative-members/ : invitation et acceptation"""

    @pytest.fixture
    def structure(self):
        return make_structure(department="31")

    @pytest.fixture
    def admin(self, structure):
        return make_user(structure=structure, is_admin=True)

    @pytest.fixture
    def simple_member(self, structure):
        return make_user(structure=structure)

    @pytest.fixture
    def pending_invitation(self, structure):
        return baker.make(
            StructurePutativeMember,
            user=make_user(),
            structure=structure,
            invited_by_admin=False,
            is_admin=False,
        )

    @pytest.mark.parametrize(
        ("make_requesting_user", "expected_status"),
        [
            pytest.param(
                lambda structure: make_user(structure=structure, is_admin=True),
                201,
                id="admin",
            ),
            pytest.param(lambda structure: make_user(is_staff=True), 201, id="staff"),
            pytest.param(
                lambda structure: make_user(is_manager=True, departments=["31"]),
                201,
                id="manager_of_the_department",
            ),
            pytest.param(
                lambda structure: make_user(is_manager=True, departments=["44"]),
                403,
                id="manager_of_another_department",
            ),
            pytest.param(
                lambda structure: make_user(structure=structure),
                403,
                id="simple_member",
            ),
            pytest.param(lambda structure: make_user(), 403, id="non_member"),
            pytest.param(lambda structure: None, 401, id="anonymous"),
        ],
    )
    def test_accept_membership_request_permissions(
        self,
        api_client,
        structure,
        pending_invitation,
        make_requesting_user,
        expected_status,
    ):
        api_client.force_authenticate(user=make_requesting_user(structure))

        response = api_client.post(
            f"/structure-putative-members/{pending_invitation.id}"
            "/accept-membership-request/"
        )

        assert response.status_code == expected_status
        accepted = expected_status == 201
        assert (
            StructureMember.objects.filter(
                user=pending_invitation.user, structure=structure
            ).exists()
            is accepted
        )
        assert (
            StructurePutativeMember.objects.filter(pk=pending_invitation.pk).exists()
            is not accepted
        )

    @pytest.mark.parametrize("is_admin", [False, True], ids=["user", "admin"])
    def test_accept_membership_request_creates_the_member(
        self, api_client, structure, admin, pending_invitation, is_admin
    ):
        pending_invitation.is_admin = is_admin
        pending_invitation.save()
        api_client.force_authenticate(user=admin)

        with patch("dora.structures.views.onboarding.onboard_user") as onboard_user:
            response = api_client.post(
                f"/structure-putative-members/{pending_invitation.id}"
                "/accept-membership-request/"
            )

        assert response.status_code == 201
        membership = StructureMember.objects.get(
            user=pending_invitation.user, structure=structure
        )
        assert membership.is_admin is is_admin
        assert len(mail.outbox) == 1
        assert onboard_user.call_count == 1

    @pytest.mark.parametrize(
        "invalidate_user",
        [
            pytest.param(lambda user: None, id="valid_user"),
            pytest.param(
                lambda user: User.objects.filter(pk=user.pk).update(is_valid=False),
                id="invalid_user",
            ),
            pytest.param(
                lambda user: User.objects.filter(pk=user.pk).update(is_active=False),
                id="inactive_user",
            ),
        ],
    )
    def test_accept_membership_request_of_an_unusable_user(
        self, api_client, admin, pending_invitation, invalidate_user
    ):
        expected_status = 404 if invalidate_user(pending_invitation.user) else 201
        api_client.force_authenticate(user=admin)

        response = api_client.post(
            f"/structure-putative-members/{pending_invitation.id}"
            "/accept-membership-request/"
        )

        assert response.status_code == expected_status

    def test_accept_unknown_membership_request(self, api_client, admin):
        api_client.force_authenticate(user=admin)

        response = api_client.post(
            "/structure-putative-members/"
            "11111111-1111-1111-1111-111111111111/accept-membership-request/"
        )

        assert response.status_code == 404

    def test_accept_membership_request_twice(
        self, api_client, structure, admin, pending_invitation
    ):
        api_client.force_authenticate(user=admin)
        url = (
            f"/structure-putative-members/{pending_invitation.id}"
            "/accept-membership-request/"
        )

        assert api_client.post(url).status_code == 201
        assert api_client.post(url).status_code == 404
        assert (
            StructureMember.objects.filter(
                user=pending_invitation.user, structure=structure
            ).count()
            == 1
        )

    def test_accept_membership_request_of_an_existing_member(
        self, api_client, structure, admin, simple_member
    ):
        # régression : une invitation résiduelle sur un membre existant
        # déclenchait "duplicate key value violates unique constraint
        # structures_unique_user_by_structure"
        invitation = baker.make(
            StructurePutativeMember,
            user=simple_member,
            structure=structure,
            invited_by_admin=False,
            is_admin=False,
        )
        api_client.force_authenticate(user=admin)

        with patch("dora.structures.views.onboarding.onboard_user") as onboard_user:
            response = api_client.post(
                f"/structure-putative-members/{invitation.id}/accept-membership-request/"
            )

        assert response.status_code == 201
        assert not StructurePutativeMember.objects.filter(pk=invitation.pk).exists()
        assert (
            StructureMember.objects.filter(
                user=simple_member, structure=structure
            ).count()
            == 1
        )
        # pas de notification : l'accès était déjà accordé
        assert not mail.outbox
        assert onboard_user.call_count == 0

    def test_cannot_invite_an_existing_member(
        self, api_client, structure, admin, simple_member
    ):
        # régression : inviter un membre existant créait une invitation en
        # doublon, qui violait la contrainte d'unicité à son acceptation
        api_client.force_authenticate(user=admin)

        response = api_client.post(
            f"/structure-putative-members/?structure={structure.slug}",
            {"is_admin": False, "user": {"email": simple_member.email}},
            format="json",
        )

        assert response.status_code == 403
        assert not StructurePutativeMember.objects.filter(
            user=simple_member, structure=structure
        ).exists()


def test_admin_cannot_move_membership_to_another_structure(api_client):
    structure_admin = make_user()
    structure = make_structure()
    membership = make_structure_member(structure_admin, structure, is_admin=True)
    other_structure = make_structure()
    api_client.force_authenticate(user=structure_admin)

    response = api_client.patch(
        f"/structure-members/{membership.id}/?structure={other_structure.slug}",
        {"is_admin": True},
        format="json",
    )

    assert response.status_code == 200
    membership.refresh_from_db()
    assert membership.structure == structure
    assert not other_structure.is_member(structure_admin)


def test_admin_demotion_locks_structure(api_client):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    make_user(structure=structure, is_admin=True)
    membership = admin.membership.get(structure=structure)
    api_client.force_authenticate(user=admin)

    with patch.object(
        Structure.objects,
        "select_for_update",
        wraps=Structure.objects.select_for_update,
    ) as select_for_update:
        response = api_client.patch(
            f"/structure-members/{membership.id}/", {"is_admin": False}
        )

    assert response.status_code == 200
    select_for_update.assert_called_once()
    membership.refresh_from_db()
    assert not membership.is_admin


@pytest.mark.parametrize(
    ("make_requesting_user", "expected_names"),
    [
        pytest.param(lambda structure: None, [], id="anonymous"),
        pytest.param(lambda structure: make_user(), [], id="non_member"),
        pytest.param(
            lambda structure: (
                StructurePutativeMember.objects.create(
                    user=make_user(), structure=structure, invited_by_admin=True
                ).user
            ),
            [],
            id="invited_by_admin",
        ),
        pytest.param(
            lambda structure: make_user(is_manager=True, departments=["44"]),
            [],
            id="manager_of_another_department",
        ),
        pytest.param(
            lambda structure: (
                StructurePutativeMember.objects.create(
                    user=make_user(), structure=structure, invited_by_admin=False
                ).user
            ),
            ["A. Dmin"],
            id="pending_member",
        ),
        pytest.param(
            lambda structure: make_user(structure=structure),
            ["A. Dmin"],
            id="member",
        ),
        pytest.param(
            lambda structure: make_user(is_manager=True, departments=["31"]),
            ["A. Dmin"],
            id="manager_of_the_department",
        ),
        pytest.param(
            lambda structure: make_user(is_staff=True), ["A. Dmin"], id="staff"
        ),
    ],
)
def test_short_admin_names_restricted_to_members_and_pending_members(
    api_client, make_requesting_user, expected_names
):
    structure = make_structure(department="31")
    make_user(structure=structure, is_admin=True, first_name="Ada", last_name="Dmin")
    api_client.force_authenticate(user=make_requesting_user(structure))

    response = api_client.get(f"/structures/{structure.slug}/")

    assert response.status_code == 200
    assert response.data["short_admin_names"] == expected_names


@pytest.mark.parametrize("params", [{}, {"page_size": "abc"}])
def test_structure_list_is_paginated_by_default(api_client, params):
    page_size = DefaultPageNumberPagination.default_page_size
    for _ in range(page_size + 1):
        make_structure()

    response = api_client.get("/structures/", params)

    assert response.status_code == 200
    assert response.data["count"] == page_size + 1
    assert len(response.data["results"]) == page_size


@pytest.mark.no_django_db
def test_page_size_is_capped():
    max_page_size = DefaultPageNumberPagination.max_page_size
    request = Request(APIRequestFactory().get("/", {"page_size": max_page_size + 1}))

    page_size = DefaultPageNumberPagination().get_page_size(request)

    assert page_size == max_page_size


def _leave(api_client, user, structure):
    api_client.force_authenticate(user=user)
    membership = StructureMember.objects.get(user=user, structure=structure)
    return api_client.delete(f"/structure-members/{membership.pk}/")


def test_last_admin_cant_leave_structure(api_client):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)

    response = _leave(api_client, admin, structure)

    assert response.status_code == 403
    assert "dernier administrateur" in response.data["detail"]["message"]
    assert structure.is_admin(admin)


@pytest.mark.parametrize(
    "other_admin_state", [{"is_active": False}, {"is_valid": False}]
)
def test_admin_cant_leave_structure_if_other_admins_unavailable(
    api_client, other_admin_state
):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    make_user(structure=structure, is_admin=True, **other_admin_state)

    response = _leave(api_client, admin, structure)

    assert response.status_code == 403
    assert structure.is_admin(admin)


def test_admin_can_leave_structure_if_another_admin_remains(api_client):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    make_user(structure=structure, is_admin=True)

    response = _leave(api_client, admin, structure)

    assert response.status_code == 204
    assert not structure.is_member(admin)


def test_staff_can_remove_last_admin(api_client):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    membership = StructureMember.objects.get(user=admin, structure=structure)
    api_client.force_authenticate(user=make_user(is_staff=True))

    response = api_client.delete(f"/structure-members/{membership.pk}/")

    assert response.status_code == 204
    assert not structure.is_member(admin)


def test_manager_can_remove_last_admin(api_client):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    membership = StructureMember.objects.get(user=admin, structure=structure)
    manager = make_user(is_manager=True, departments=[structure.department])
    api_client.force_authenticate(user=manager)

    response = api_client.delete(f"/structure-members/{membership.pk}/")

    assert response.status_code == 204
    assert not structure.is_member(admin)


@pytest.mark.parametrize(
    "other_admin_state", [{"is_active": False}, {"is_valid": False}]
)
def test_admin_cant_demote_self_if_other_admins_unavailable(
    api_client, other_admin_state
):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    make_user(structure=structure, is_admin=True, **other_admin_state)
    membership = StructureMember.objects.get(user=admin, structure=structure)
    api_client.force_authenticate(user=admin)

    response = api_client.patch(
        f"/structure-members/{membership.pk}/", {"is_admin": False}
    )

    assert response.status_code == 403
    assert "dernier administrateur" in response.data["detail"]["message"]
    assert structure.is_admin(admin)


def test_admin_can_demote_unavailable_admin(api_client):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    inactive_admin = make_user(structure=structure, is_admin=True, is_active=False)
    membership = StructureMember.objects.get(user=inactive_admin, structure=structure)
    api_client.force_authenticate(user=admin)

    response = api_client.patch(
        f"/structure-members/{membership.pk}/", {"is_admin": False}
    )

    assert response.status_code == 200
    assert not structure.is_admin(inactive_admin)


def test_manager_can_demote_last_admin(api_client):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    membership = StructureMember.objects.get(user=admin, structure=structure)
    manager = make_user(is_manager=True, departments=[structure.department])
    api_client.force_authenticate(user=manager)

    response = api_client.patch(
        f"/structure-members/{membership.pk}/", {"is_admin": False}
    )

    assert response.status_code == 200
    assert not structure.is_admin(admin)
