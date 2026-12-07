from datetime import date

import pytest
from data_inclusion.schema.v1 import ModeAccueil
from data_inclusion.schema.v1 import Service as DiService
from data_inclusion.schema.v1.publics import Public as DiPublic
from django.contrib.gis.geos import Point
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.timezone import timedelta
from model_bakery import baker
from pydantic import ValidationError

from dora.core.constants import WGS84
from dora.core.test_utils import make_service, make_structure, make_user
from dora.data_inclusion.enums import TypologieStructure
from dora.decoupage_administratif.models import City, Department
from dora.services.models import (
    AccessCondition,
    BeneficiaryAccessMode,
    CoachOrientationMode,
    Credential,
    FundingLabel,
    LocationKind,
    Requirement,
    ServiceFee,
    ServiceStatus,
    ServiceSubCategory,
)
from dora.structures.models import StructureSource


@pytest.fixture
def authenticated_user(api_client, settings):
    user = baker.make("users.User", is_valid=True, email=settings.DATA_INCLUSION_EMAIL)
    api_client.force_authenticate(user=user)
    return user


@pytest.fixture
def setup_structure_data():
    baker.make("decoupage_administratif.City", name="Robinboeuf CEDEX", code="09890")


# API publique : structures


def test_structures_api_response_need_di_user(api_client):
    response = api_client.get("/api/v2/structures/")

    assert 401 == response.status_code


def test_structures_api_response(authenticated_user, api_client):
    response = api_client.get("/api/v2/structures/")

    assert 200, response.status_code
    assert [] == response.data


def test_structure_with_published_service_is_included(authenticated_user, api_client):
    """Structure avec au moins un service publié est incluse (même sans membre)"""
    structure = make_structure(user=None)
    make_service(structure=structure, status=ServiceStatus.PUBLISHED)

    response = api_client.get("/api/v2/structures/")

    assert 200 == response.status_code
    structure_ids = [s["id"] for s in response.data]
    assert str(structure.id) in structure_ids


def test_structure_with_published_service_and_member_is_included(
    authenticated_user, api_client
):
    """Structure avec service publié ET membre réel est incluse"""
    user = make_user()
    structure = make_structure(user=user)
    make_service(structure=structure, status=ServiceStatus.PUBLISHED)

    response = api_client.get("/api/v2/structures/")

    assert 200 == response.status_code
    structure_ids = [s["id"] for s in response.data]
    assert str(structure.id) in structure_ids


def test_structure_without_published_service_but_with_member_is_included(
    authenticated_user, api_client
):
    """Structure sans service publié mais avec au moins un membre réel est incluse"""
    user = make_user()
    structure = make_structure(user=user)
    # Pas de service publié, seulement un brouillon
    make_service(structure=structure, status=ServiceStatus.DRAFT)

    response = api_client.get("/api/v2/structures/")

    assert 200 == response.status_code
    structure_ids = [s["id"] for s in response.data]
    assert str(structure.id) in structure_ids


def test_structure_without_published_service_and_without_member_is_excluded(
    authenticated_user, api_client
):
    """Structure sans service publié et sans membre réel est exclue"""
    structure = make_structure(user=None)
    # Pas de service publié, seulement un brouillon
    make_service(structure=structure, status=ServiceStatus.DRAFT)

    response = api_client.get("/api/v2/structures/")

    assert 200 == response.status_code
    structure_ids = [s["id"] for s in response.data]
    assert str(structure.id) not in structure_ids


def test_structure_without_services_and_without_member_is_excluded(
    authenticated_user, api_client
):
    """Structure sans aucun service et sans membre réel est exclue"""
    structure = make_structure(user=None)

    response = api_client.get("/api/v2/structures/")

    assert 200 == response.status_code
    structure_ids = [s["id"] for s in response.data]
    assert str(structure.id) not in structure_ids


def test_obsolete_structure_with_published_service_is_excluded(
    authenticated_user, api_client
):
    """Structure obsolète avec service publié est exclue"""
    structure = make_structure(user=None, is_obsolete=True)
    make_service(structure=structure, status=ServiceStatus.PUBLISHED)

    response = api_client.get("/api/v2/structures/")

    assert 200 == response.status_code
    structure_ids = [s["id"] for s in response.data]
    assert str(structure.id) not in structure_ids


def test_obsolete_structure_with_member_is_excluded(authenticated_user, api_client):
    """Structure obsolète avec membre réel est exclue"""
    user = make_user()
    structure = make_structure(user=user, is_obsolete=True)

    response = api_client.get("/api/v2/structures/")

    assert 200 == response.status_code
    structure_ids = [s["id"] for s in response.data]
    assert str(structure.id) not in structure_ids


def test_structures_serialization_exemple(
    setup_structure_data, authenticated_user, api_client, settings
):
    # Example adapté de la doc data·inclusion :
    # https://www.data.inclusion.beta.gouv.fr/schemas-de-donnees-de-loffre/schema-des-structures-et-services-dinsertion
    typology = TypologieStructure.ASSO
    source = StructureSource.objects.get(value="solidagregateur")
    parent = make_structure()

    struct = make_structure(
        siret="60487647500499",
        # rna="W123456789",
        name="MOBILETTE",
        # city="Robinboeuf CEDEX",
        postal_code="09891",
        city_code="09890",
        address1="RUE DE LECLERCQ",
        address2="HOTEL DE VILLE",
        longitude=7.848133,
        latitude=48.7703,
        typology=typology.value,
        phone="0102030405",
        email="julie@example.net",
        url="https://www.asso-gonzalez.net/",
        description="L’association Mobilette propose des solutions de déplacement aux personnes pour qui la non mobilité est un frein à l’insertion professionnelle : - connaissance de l'offre de transport du territoire - accès à un véhicule 2 ou 4 roues - transport solidaire - accès au permis",
        source=source,
        parent=parent,
        opening_hours='Mo-Fr 10:00-20:00 "sur rendez-vous"; PH off',
        accesslibre_url="https://acceslibre.beta.gouv.fr/app/29-lampaul-plouarzel/a/bibliotheque-mediatheque/erp/mediatheque-13/",
        other_labels=[
            "Nièvre médiation numérique",
        ],
    )
    struct.modification_date = "2022-04-28T16:53:11Z"
    s1 = make_service(structure=struct, status=ServiceStatus.PUBLISHED)
    s1.subcategories.add(
        ServiceSubCategory.objects.get(
            value="choisir-un-metier--confirmer-son-choix-de-metier"
        )
    )
    s2 = make_service(structure=struct, status=ServiceStatus.PUBLISHED)
    s2.subcategories.add(
        ServiceSubCategory.objects.get(
            value="mobilite--entretenir-reparer-son-vehicule"
        )
    )
    struct.reseaux_porteurs = ["afpa", "caf"]
    struct.save()
    response = api_client.get(f"/api/v2/structures/{struct.id}/")

    assert 200 == response.status_code
    data = response.json()
    assert data == {
        "accessibilite": "https://acceslibre.beta.gouv.fr/app/29-lampaul-plouarzel/a/bibliotheque-mediatheque/erp/mediatheque-13/",
        "adresse": "RUE DE LECLERCQ",
        "antenne": True,
        "code_insee": "09890",
        "code_postal": "09891",
        "commune": "Robinboeuf CEDEX",
        "complement_adresse": "HOTEL DE VILLE",
        "courriel": "julie@example.net",
        "date_maj": "2022-04-28T16:53:11Z",
        "description": "L’association Mobilette propose des solutions de déplacement aux personnes pour qui la non mobilité est un frein à l’insertion professionnelle : - connaissance de l'offre de transport du territoire - accès à un véhicule 2 ou 4 roues - transport solidaire - accès au permis",
        "horaires_ouverture": 'Mo-Fr 10:00-20:00 "sur rendez-vous"; PH off',
        "id": str(struct.id),
        "labels_autres": ["Nièvre médiation numérique"],
        "latitude": 48.7703,
        "lien_source": f"{settings.FRONTEND_URL}/structures/{struct.slug}",
        "longitude": 7.848133,
        "nom": "MOBILETTE",
        "presentation_detail": "L’association Mobilette propose des solutions de déplacement aux personnes pour qui la non mobilité est un frein à l’insertion professionnelle : - connaissance de l'offre de transport du territoire - accès à un véhicule 2 ou 4 roues - transport solidaire - accès au permis",
        "presentation_resume": None,
        "reseaux_porteurs": ["afpa", "caf"],
        "rna": None,
        "siret": "60487647500499",
        "parent_siret": parent.siret,
        "site_web": "https://www.asso-gonzalez.net/",
        "source": "solidagregateur",
        "telephone": "0102030405",
        "thematiques": None,
        "typologie": "ASSO",
    }


# API publique : services


def test_services_api_response(authenticated_user, api_client):
    response = api_client.get("/api/v2/services/")

    assert 200 == response.status_code
    assert [] == response.data


def test_services_api_response_need_di_user(api_client):
    response = api_client.get("/api/v2/services/")

    assert 401 == response.status_code


def test_unpublished_service_is_not_serialized(authenticated_user, api_client):
    service = make_service(status=ServiceStatus.DRAFT)
    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert 404 == response.status_code


def test_service_serialization_exemple(authenticated_user, api_client, settings):
    # Example adapté de la doc data·inclusion :
    # https://www.data.inclusion.beta.gouv.fr/schemas-de-donnees-de-loffre/schema-des-structures-et-services-dinsertion
    baker.make(Department, code="29", name="Finistère", region="53")
    baker.make(
        City,
        code="29188",
        name="Plougasnou",
        department="29",
        epci="",
        region="53",
        center=Point(3.8, 48.7, srid=WGS84),
    )

    user = make_user()
    structure = make_structure(user=user)
    service = make_service(
        structure=structure,
        status=ServiceStatus.PUBLISHED,
        name="TISF",
        description=(
            "Accompagnement des familles à domicile\n\n"
            "Service de proximité visant à soutenir les familles ayant la "
            "responsabilité de jeunes enfants, en particulier les familles "
            "monoparentales."
        ),
        fee_condition=ServiceFee.objects.get(value="payant"),
        fee_details="10 €",
        diffusion_zone_type="department",
        diffusion_zone_details="29",
        address1="25 route de Morlaix",
        city_code="29188",
        postal_code="29630",
        contact_name="Prénom Nom",
        contact_email="contact@alys.fr",
        contact_phone="0278911262",
        is_contact_info_public=True,
        publication_date="2023-02-04T12:34:44Z",
        modification_date="2023-03-11T16:54:10Z",
        geom=Point(3.76855, 23.88654, srid=WGS84),
        recurrence="Tu 09:00-12:00;We 14:00-17:00",
        horaires_accueil="Mo-Fr 08:30-12:30; PH off",
        coach_orientation_modes_other="Mêmes modalités que pour les bénéficiaires",
        beneficiaries_access_modes_other="Contacter conseiller(e) Pôle Emploi",
        appointment_link="https://example.com",
        kind="formation",
        publics=[
            DiPublic.ETUDIANTS.value,
            DiPublic.FAMILLES.value,
            DiPublic.FEMMES.value,
        ],
        publics_precisions="Précision des publics",
        conditions_acces="Acceptation du Pass IAE\nBonne connaissance du français oral et écrit\nCarte d'identité, passeport ou permis de séjour",
        mobilisation_modes=[
            "envoyer-un-courriel",
            "utiliser-lien-mobilisation",
        ],
        mobilisable_by=["professionnels", "usagers"],
        zone_eligibilite=["29"],
        mobilisation_link="https://example.com",
    )

    service.subcategories.add(
        ServiceSubCategory.objects.get(
            value="choisir-un-metier--confirmer-son-choix-de-metier"
        )
    )
    service.location_kinds.add(
        LocationKind.objects.get(value=ModeAccueil.EN_PRESENTIEL)
    )
    service.location_kinds.add(LocationKind.objects.get(value=ModeAccueil.A_DISTANCE))
    service.access_conditions.add(
        baker.make(AccessCondition, name="Acceptation du Pass IAE")
    )
    service.requirements.add(
        baker.make(Requirement, name="Bonne connaissance du français oral et écrit"),
    )
    service.credentials.add(
        baker.make(Credential, name="Carte d'identité, passeport ou permis de séjour"),
    )
    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="envoyer-un-mail"),
        CoachOrientationMode.objects.get(value="formulaire-dora"),
        CoachOrientationMode.objects.get(
            value="envoyer-un-mail-avec-une-fiche-de-prescription"
        ),
    )
    service.beneficiaries_access_modes.add(
        BeneficiaryAccessMode.objects.get(value="envoyer-un-mail")
    )

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert 200 == response.status_code
    data = response.json()
    expected = {
        "adresse": "25 route de Morlaix",
        "code_insee": "29188",
        "code_postal": "29630",
        "commune": "Plougasnou",
        "complement_adresse": None,
        "conditions_acces": "Acceptation du Pass IAE\nBonne connaissance du français oral et écrit\nCarte d'identité, passeport ou permis de séjour",
        "contact_nom_prenom": "Prénom Nom",
        "contact_public": True,
        "courriel": "contact@alys.fr",
        "cumulable": True,
        "date_creation": "2023-02-04T12:34:44Z",
        "date_maj": "2023-03-11T16:54:10Z",
        "date_suspension": None,
        "description": (
            "Accompagnement des familles à domicile\n\n"
            "Service de proximité visant à soutenir les familles ayant la "
            "responsabilité de jeunes enfants, en particulier les familles "
            "monoparentales."
        ),
        "temps_passe_duree_hebdomadaire": None,
        "temps_passe_semaines": None,
        "formulaire_en_ligne": service.get_dora_form_url(),
        "frais_autres": "10 €",
        "frais": "payant",
        "id": str(service.id),
        "justificatifs": ["Carte d'identité, passeport ou permis de séjour"],
        "latitude": 23.88654,
        "lien_source": f"{settings.FRONTEND_URL}/services/{service.slug}",
        "longitude": 3.76855,
        "modes_accueil": ["a-distance", "en-presentiel"],
        "nom": "TISF",
        "pre_requis": ["Bonne connaissance du français oral et écrit"],
        "prise_rdv": "https://example.com",
        "publics": ["etudiants", "familles", "femmes"],
        "publics_precisions": "Précision des publics",
        "recurrence": "Tu 09:00-12:00;We 14:00-17:00",
        "horaires_accueil": "Mo-Fr 08:30-12:30; PH off",
        "source": None,
        "structure_id": str(structure.id),
        "telephone": "0278911262",
        "thematiques": ["choisir-un-metier--confirmer-son-choix-de-metier"],
        "types": ["formation"],
        "zone_diffusion_code": "29",
        "zone_diffusion_nom": "Finistère",
        "zone_diffusion_type": "departement",
        "zone_eligibilite": ["29"],
        "modes_orientation_accompagnateur": [
            "completer-le-formulaire-dadhesion",
            "envoyer-un-mail",
            "envoyer-un-mail-avec-une-fiche-de-prescription",
        ],
        "modes_orientation_accompagnateur_autres": "Mêmes modalités que pour les bénéficiaires",
        "modes_orientation_beneficiaire": ["envoyer-un-mail"],
        "modes_orientation_beneficiaire_autres": "Contacter conseiller(e) Pôle Emploi",
        "modes_mobilisation": [
            "envoyer-un-courriel",
            "utiliser-lien-mobilisation",
        ],
        "mobilisable_par": ["professionnels", "usagers"],
        "mobilisation_precisions": None,
        "lien_mobilisation": "https://example.com",
    }
    # Compare with order-independent list fields
    for key in (
        "modes_accueil",
        "modes_orientation_accompagnateur",
        "modes_mobilisation",
        "mobilisable_par",
    ):
        assert sorted(data[key]) == sorted(expected[key])
    for key, expected_val in expected.items():
        if key not in (
            "modes_accueil",
            "modes_orientation_accompagnateur",
            "modes_mobilisation",
            "mobilisable_par",
        ):
            assert data[key] == expected_val


def test_service_publics_export_empty_maps_to_tous_publics(
    authenticated_user, api_client
):
    service = make_service(status=ServiceStatus.PUBLISHED, publics=[])

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    assert response.json()["publics"] == ["tous-publics"]


def test_service_publics_export_all_maps_to_tous_publics(
    authenticated_user, api_client
):
    all_real_publics = [p.value for p in DiPublic if p != DiPublic.TOUS_PUBLICS]
    service = make_service(status=ServiceStatus.PUBLISHED, publics=all_real_publics)

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    assert response.json()["publics"] == ["tous-publics"]


def test_service_serialization_complementary_di_fields(authenticated_user, api_client):
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        forms=["structure-id/dossier-inscription.pdf"],
        online_form="https://example.com/formulaire-inscription",
    )
    service.funding_labels.set(
        [
            FundingLabel.objects.create(label="France Travail", value="france-travail"),
            FundingLabel.objects.create(
                label="Conseil départemental", value="conseil-departemental"
            ),
        ]
    )

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    data = response.json()
    assert data["labels_financement"] == [
        "Conseil départemental",
        "France Travail",
    ]
    assert data["documents_a_completer"] == [
        {
            "nom": "dossier-inscription.pdf",
            "fichier": "structure-id/dossier-inscription.pdf",
        }
    ]
    assert data["formulaire_en_ligne_a_completer"] == (
        "https://example.com/formulaire-inscription"
    )


def test_service_serialization_complementary_di_fields_empty(
    authenticated_user, api_client
):
    service = make_service(status=ServiceStatus.PUBLISHED, forms=[], online_form="")

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    data = response.json()
    assert data["labels_financement"] == []
    assert data["documents_a_completer"] == []
    assert data["formulaire_en_ligne_a_completer"] is None


def test_service_serialization_formulaire_en_ligne(
    authenticated_user, api_client, settings
):
    # Initialisation du service
    service = make_service(status=ServiceStatus.PUBLISHED)
    service.coach_orientation_modes.clear()
    service.coach_orientation_modes_external_form_link = "http://example.com/coach-form"
    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora"),
        CoachOrientationMode.objects.get(value="completer-le-formulaire-dadhesion"),
    )
    service.beneficiaries_access_modes.clear()
    service.beneficiaries_access_modes.add(
        BeneficiaryAccessMode.objects.get(value="completer-le-formulaire-dadhesion")
    )
    service.beneficiaries_access_modes_external_form_link = (
        "http://example.com/beneficiary-form"
    )
    service.online_form = "http://example.com/online-form"
    service.save()

    # Formulaire en ligne = formulaire accompagnateur
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert response.status_code == 200
    json = response.json()
    assert json["formulaire_en_ligne"] == "http://example.com/coach-form"

    # Formulaire en ligne = formulaire bénéficiaire
    service.coach_orientation_modes.remove(
        CoachOrientationMode.objects.get(value="completer-le-formulaire-dadhesion")
    )
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert response.status_code == 200
    json = response.json()
    assert json["formulaire_en_ligne"] == "http://example.com/beneficiary-form"

    # Formulaire en ligne = formulaire DORA
    service.beneficiaries_access_modes.remove(
        BeneficiaryAccessMode.objects.get(value="completer-le-formulaire-dadhesion")
    )
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert response.status_code == 200
    json = response.json()
    assert json["formulaire_en_ligne"] == service.get_dora_form_url()

    # Formulaire en ligne = lien documents
    service.coach_orientation_modes.remove(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert response.status_code == 200
    json = response.json()
    assert json["formulaire_en_ligne"] == "http://example.com/online-form"

    # Formulaire en ligne = aucun
    service.online_form = ""
    service.save()
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert response.status_code == 200
    json = response.json()
    assert json["formulaire_en_ligne"] is None


def test_service_serialization_exemple_need_di_user(api_client):
    baker.make(Department, code="29", name="Finistère", region="53")
    baker.make(
        City,
        code="29188",
        name="Plougasnou",
        department="29",
        epci="",
        region="53",
        center=Point(3.8, 48.7, srid=WGS84),
    )

    structure = make_structure()
    service = make_service(
        structure=structure,
        status=ServiceStatus.PUBLISHED,
        name="TISF",
        description=(
            "Accompagnement des familles à domicile\n\n"
            "Service de proximité visant à soutenir les familles ayant la "
            "responsabilité de jeunes enfants, en particulier les familles "
            "monoparentales."
        ),
        fee_condition=ServiceFee.objects.get(value="payant"),
        fee_details="10 €",
        diffusion_zone_type="department",
        diffusion_zone_details="29",
        address1="25 route de Morlaix",
        city_code="29188",
        postal_code="29630",
        contact_name="Prénom Nom",
        contact_email="contact@alys.fr",
        contact_phone="0278911262",
        is_contact_info_public=True,
        publication_date="2023-02-04T12:34:44Z",
        modification_date="2023-03-11T16:54:10Z",
        geom=Point(3.76855, 23.88654, srid=WGS84),
        recurrence="Tu 09:00-12:00;We 14:00-17:00",
        kind="formation",
        publics=[
            DiPublic.ETUDIANTS.value,
            DiPublic.FAMILLES.value,
            DiPublic.FEMMES.value,
        ],
        publics_precisions="Précision des publics",
    )

    service.subcategories.add(
        ServiceSubCategory.objects.get(
            value="choisir-un-metier--confirmer-son-choix-de-metier"
        )
    )
    service.location_kinds.add(
        LocationKind.objects.get(value=ModeAccueil.EN_PRESENTIEL)
    )
    service.location_kinds.add(LocationKind.objects.get(value=ModeAccueil.A_DISTANCE))
    service.requirements.add(
        baker.make(Requirement, name="Bonne connaissance du français oral et écrit"),
    )
    service.credentials.add(
        baker.make(Credential, name="Carte d'identité, passeport ou permis de séjour"),
    )

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert 401 == response.status_code


def test_service_from_obsolete_structure_is_excluded(authenticated_user, api_client):
    user = make_user()
    structure = make_structure(user=user)
    structure.is_obsolete = True
    structure.save()
    service = make_service(structure=structure, status=ServiceStatus.PUBLISHED)
    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert 404 == response.status_code


def test_service_from_orphan_structure_is_excluded(authenticated_user, api_client):
    structure = make_structure(user=None)
    structure.save()
    service = make_service(structure=structure, status=ServiceStatus.PUBLISHED)
    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert 404 == response.status_code


def test_service_with_suspension_date_in_the_past_is_excluded(
    authenticated_user, api_client
):
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        suspension_date=timezone.now() - timedelta(days=1),
    )
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert 404 == response.status_code


def test_service_with_suspension_date_in_the_future_is_included(
    authenticated_user, api_client
):
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        suspension_date=timezone.now() + timedelta(days=1),
    )
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert 200 == response.status_code


def test_service_without_suspension_date_is_included(authenticated_user, api_client):
    service = make_service(status=ServiceStatus.PUBLISHED, suspension_date=None)
    response = api_client.get(f"/api/v2/services/{service.id}/")
    assert 200 == response.status_code


def test_service_includes_contact_info_even_when_not_public(
    authenticated_user, api_client
):
    service = make_service(
        is_contact_info_public=False,
        status=ServiceStatus.PUBLISHED,
        contact_email="private@email.com",
        contact_phone="0123456789",
        contact_name="Test Person",
    )
    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200

    assert response.data["courriel"] == "private@email.com"
    assert response.data["telephone"] == "0123456789"
    assert response.data["contact_nom_prenom"] == "Test Person"
    assert response.data["contact_public"] is False


def test_service_transforms_empty_eligibility_zone_list_to_national_code(
    authenticated_user, api_client
):
    service = make_service(status=ServiceStatus.PUBLISHED, zone_eligibilite=[])

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200

    assert response.data["zone_eligibilite"] == ["france"]


def test_orientable_service_with_dora_form_passes_internal_emplois_form_url_as_lien_mobilisation(
    authenticated_user,
    api_client,
):
    service = make_service(
        status=ServiceStatus.PUBLISHED, contact_email="contact@email.com"
    )

    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200

    assert response.data["lien_mobilisation"] == service.get_emplois_form_url()
    assert response.data["modes_mobilisation"] == ["utiliser-lien-mobilisation"]


def test_non_orientable_service_passes_stored_mobilisation_link_as_lien_mobilisation(
    authenticated_user,
    api_client,
):
    service = make_service(
        status=ServiceStatus.PUBLISHED, mobilisation_link="https://my-link.com"
    )

    response = api_client.get(
        f"/api/v2/services/{service.id}/",
    )
    assert response.status_code == 200

    assert response.data["lien_mobilisation"] == "https://my-link.com"
    assert response.data["modes_mobilisation"] == ["utiliser-lien-mobilisation"]


# API publique : modes et lien de mobilisation


def test_modes_mobilisation_is_sorted_and_includes_the_link_mode(
    authenticated_user, api_client
):
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        contact_email="contact@email.com",
        mobilisation_modes=["telephoner", "envoyer-un-courriel", "se-presenter"],
    )
    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    assert response.json()["modes_mobilisation"] == [
        "envoyer-un-courriel",
        "se-presenter",
        "telephoner",
        "utiliser-lien-mobilisation",
    ]


def test_modes_mobilisation_is_stable_across_requests(authenticated_user, api_client):
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        contact_email="contact@email.com",
        mobilisation_modes=["telephoner", "envoyer-un-courriel", "se-presenter"],
    )
    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )

    orders = {
        tuple(
            api_client.get(f"/api/v2/services/{service.id}/").json()[
                "modes_mobilisation"
            ]
        )
        for _ in range(5)
    }

    assert len(orders) == 1


def test_modes_mobilisation_does_not_duplicate_a_declared_link_mode(
    authenticated_user, api_client
):
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        contact_email="contact@email.com",
        mobilisation_modes=["utiliser-lien-mobilisation", "telephoner"],
    )
    service.coach_orientation_modes.add(
        CoachOrientationMode.objects.get(value="formulaire-dora")
    )

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    assert response.json()["modes_mobilisation"] == [
        "telephoner",
        "utiliser-lien-mobilisation",
    ]


def test_modes_mobilisation_deduplicates_stored_values(authenticated_user, api_client):
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        mobilisation_modes=["telephoner", "telephoner", "se-presenter"],
    )

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    assert response.json()["modes_mobilisation"] == ["se-presenter", "telephoner"]


def test_modes_mobilisation_is_null_when_there_is_nothing_to_declare(
    authenticated_user, api_client
):
    # Un tableau vide est refusé par le schéma data·inclusion
    # (« Set should have at least 1 item ») : il faut `null`.
    service = make_service(status=ServiceStatus.PUBLISHED, mobilisation_modes=[])

    response = api_client.get(f"/api/v2/services/{service.id}/")

    assert response.status_code == 200
    assert response.json()["modes_mobilisation"] is None
    assert response.json()["lien_mobilisation"] is None


@pytest.mark.parametrize(
    ("mobilisation_modes", "mobilisation_link", "dora_form", "contact_email"),
    [
        pytest.param([], None, False, "", id="nothing"),
        pytest.param([], None, True, "contact@email.com", id="dora_form_only"),
        pytest.param(
            ["telephoner"], "https://exemple.fr/perso", False, "", id="custom_link"
        ),
        pytest.param(
            ["utiliser-lien-mobilisation"],
            "https://exemple.fr/perso",
            False,
            "",
            id="custom_link_declared",
        ),
    ],
)
def test_mobilisation_payload_is_accepted_by_the_di_schema(
    authenticated_user,
    api_client,
    mobilisation_modes,
    mobilisation_link,
    dora_form,
    contact_email,
):
    # Le flux est consommé par data·inclusion : les deux champs doivent passer son
    # schéma dans toutes les combinaisons produites par le sérialiseur.
    service = make_service(
        status=ServiceStatus.PUBLISHED,
        description="Une description de service assez longue pour le schéma.",
        mobilisation_modes=mobilisation_modes,
        mobilisation_link=mobilisation_link,
        contact_email=contact_email,
    )
    if dora_form:
        service.coach_orientation_modes.add(
            CoachOrientationMode.objects.get(value="formulaire-dora")
        )

    data = api_client.get(f"/api/v2/services/{service.id}/").json()

    # L'instanciation EST la vérification : le schéma lève `ValidationError` si la paire
    # (`modes_mobilisation`, `lien_mobilisation`) ne lui convient pas. Les autres champs
    # ne sont là que pour former un service valide autour d'elle, et ne sont pas testés.
    try:
        DiService(
            source="dora",
            structure_id=data["structure_id"],
            id=data["id"],
            nom=data["nom"],
            description=data["description"],
            # Figée : le flux expose un horodatage, là où le schéma attend une date.
            # Hors sujet ici, mais c'est une divergence réelle, non couverte.
            date_maj=date(2026, 1, 1),
            modes_mobilisation=data["modes_mobilisation"],
            lien_mobilisation=data["lien_mobilisation"],
        )
    except ValidationError as exc:
        pytest.fail(
            f"payload refusé par le schéma data·inclusion :\n"
            f"  modes_mobilisation = {data['modes_mobilisation']!r}\n"
            f"  lien_mobilisation  = {data['lien_mobilisation']!r}\n{exc}"
        )


def test_services_list_does_not_query_per_service(authenticated_user, api_client):
    # `lien_mobilisation` et `modes_mobilisation` dérivent du même calcul, qui interroge
    # la « white-list » France Travail : il doit rester mémoïsé et préchargé.
    def build(count):
        for _ in range(count):
            service = make_service(
                status=ServiceStatus.PUBLISHED, contact_email="contact@email.com"
            )
            service.coach_orientation_modes.add(
                CoachOrientationMode.objects.get(value="formulaire-dora")
            )

    def count_queries():
        with CaptureQueriesContext(connection) as ctx:
            response = api_client.get("/api/v2/services/")
            assert response.status_code == 200
        return len(ctx.captured_queries)

    build(2)
    with_two = count_queries()
    build(4)
    with_six = count_queries()

    assert with_two == with_six
