import importlib

from django.apps import apps as django_apps
from django.conf import settings

from dora.core.test_utils import make_model, make_service, make_structure
from dora.services.enums import ServiceStatus
from dora.services.models import (
    CoachOrientationMode,
    FranceTravailOrientableService,
)

recompute_migration = importlib.import_module(
    "dora.services.migrations.0028_emplois_orientation_form_used_for_mobilisation_link"
)


def get_emplois_orientation_form_url(service_id):
    return f"{settings.EMPLOIS_FRONTEND_URL}/insertion/orientations/dora--{service_id}/job-seeker"


def run_migration():
    recompute_migration.give_eligible_services_a_mobilisation_link(django_apps, None)


def test_orientable_service_with_dora_form_activated_gets_emplois_orientation_form_for_mobilisation_link():
    orientable_service = make_service(
        status=ServiceStatus.PUBLISHED, contact_email="contact@email.com"
    )

    orientable_service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )

    run_migration()

    orientable_service.refresh_from_db()

    assert orientable_service.mobilisation_link == get_emplois_orientation_form_url(
        orientable_service.pk
    )


def test_orientable_service_without_dora_form_activated_has_no_mobilisation_link():
    orientable_service = make_service(
        status=ServiceStatus.PUBLISHED, contact_email="contact@email.com"
    )

    run_migration()

    orientable_service.refresh_from_db()

    assert orientable_service.mobilisation_link is None


def test_non_orientable_service_gets_no_mobilisation_link():
    non_orientable_service = make_service()

    non_orientable_service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )

    run_migration()

    non_orientable_service.refresh_from_db()

    assert non_orientable_service.mobilisation_link is None


def test_service_orientable_only_through_france_travail_gets_mobilisation_link():
    ft_structure = make_structure(reseaux_porteurs=["france-travail"])
    service = make_service(status=ServiceStatus.PUBLISHED, structure=ft_structure)
    assert not service.contact_email

    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )
    FranceTravailOrientableService(structure=ft_structure, service=service).save()
    assert service.is_orientable()

    run_migration()

    service.refresh_from_db()

    assert service.mobilisation_link == get_emplois_orientation_form_url(service.pk)


def test_published_service_without_contact_email_nor_france_travail_has_no_mobilisation_link():
    # Témoin du test précédent : sans ligne France Travail, le même service n'est pas
    # orientable, faute d'e-mail de contact.
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        structure=make_structure(reseaux_porteurs=["france-travail"]),
    )
    assert not service.contact_email

    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )
    assert not service.is_orientable()

    run_migration()

    service.refresh_from_db()

    assert service.mobilisation_link is None


def test_model_is_left_untouched():
    model = make_model(contact_email="contact@email.com")
    model.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )
    checksum_before = model.sync_checksum

    run_migration()

    model.refresh_from_db()

    assert model.mobilisation_link is None
    assert model.sync_checksum == checksum_before


def test_migration_url_matches_the_model_method():
    # La formule est figée dans la migration, et donc dupliquée de
    # `Service.get_emplois_form_url()`. Les deux doivent rester identiques tant que
    # le format d'URL ne change pas volontairement : ce test est le signal du jour où
    # il change, pour que la migration ne soit pas modifiée avec lui.
    service = make_service()

    assert (
        recompute_migration.get_emplois_orientation_form_url(service.pk)
        == service.get_emplois_form_url()
    )
