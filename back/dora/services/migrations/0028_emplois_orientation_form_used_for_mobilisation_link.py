"""
Pour distinguer entre les services qui sont orientables par le formulaire interne
des emplois, on a besoin de donner l'url de ce formulaire-ci aux services élgibiles.

Vu que les services sans lien mobilisation sont orientables par le formulaire interne
dans les emplois, il faut qu'on évalue ces services-là. Par contre,
les modèles n'ont pas de statut and ne sont pas orientable donc on les exclut donc il
n'y pas besoin de recalculer les checksums.
"""

from django.conf import settings
from django.db import migrations
from django.db.models import Exists, OuterRef

BATCH = 500


def get_emplois_orientation_form_url(service_id):
    emplois_uid = f"dora--{service_id}"

    return f"{settings.EMPLOIS_FRONTEND_URL}/insertion/orientations/{emplois_uid}/job-seeker"


def is_orientable(service):
    siret = service.structure.siret
    structure_blacklisted = bool(siret) and siret[0:9] in (
        settings.ORIENTATION_SIRENE_BLACKLIST
    )

    return bool(
        service.is_orientable_ft_service
        or (
            not service.structure.disable_orientation_form
            and not structure_blacklisted
            and service.contact_email
        )
    )


def give_eligible_services_a_mobilisation_link(apps, schema_editor):
    """
    Si un service n'a pas de lien de mobilisation et qu'il est orientable par le
    formulaire Dora, son lien de mobilisation devient le lien vers le formulaire
    d'orientation interne des emplois.
    """

    Service = apps.get_model("services", "Service")
    FranceTravailOrientableService = apps.get_model(
        "services", "FranceTravailOrientableService"
    )

    # Le statut publié écarte déjà les modèles, dont le statut est nul ; `is_model`
    # reste explicite pour que le filtre se lise sans connaître cette subtilité.
    qs = (
        Service.objects.filter(
            mobilisation_link__isnull=True,
            status="PUBLISHED",
            is_model=False,
            coach_orientation_modes__value="formulaire-dora",
        )
        .annotate(
            is_orientable_ft_service=Exists(
                FranceTravailOrientableService.objects.filter(service_id=OuterRef("pk"))
            )
        )
        .select_related("structure")
        .distinct()
        .iterator(chunk_size=BATCH)
    )

    services_to_update = []
    updated_count = 0

    for service in qs:
        if not is_orientable(service):
            continue

        service.mobilisation_link = get_emplois_orientation_form_url(service.pk)
        services_to_update.append(service)

        if len(services_to_update) >= BATCH:
            Service.objects.bulk_update(services_to_update, ["mobilisation_link"])
            updated_count += len(services_to_update)
            services_to_update = []

    if services_to_update:
        Service.objects.bulk_update(services_to_update, ["mobilisation_link"])
        updated_count += len(services_to_update)

    return updated_count


class Migration(migrations.Migration):
    dependencies = [
        ("services", "0027_recompute_mobilisation_link"),
    ]

    operations = [
        migrations.RunPython(
            give_eligible_services_a_mobilisation_link, migrations.RunPython.noop
        ),
    ]
