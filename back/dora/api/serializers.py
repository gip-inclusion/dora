# from django.core.files.storage import default_storage
from data_inclusion.schema.v1 import ModeMobilisation
from data_inclusion.schema.v1.publics import Public as DiPublic
from rest_framework import serializers

from dora.services.models import (
    Service,
)
from dora.services.utils import normalize_publics
from dora.structures.models import Structure

MOBILISATION_LINK_MODE = ModeMobilisation.UTILISER_LIEN_MOBILISATION.value

############
# V2
############


class StructureSerializer(serializers.ModelSerializer):
    accessibilite = serializers.SerializerMethodField()
    adresse = serializers.SerializerMethodField()
    antenne = serializers.SerializerMethodField()
    code_insee = serializers.SerializerMethodField()
    code_postal = serializers.SerializerMethodField()
    commune = serializers.SerializerMethodField()
    complement_adresse = serializers.SerializerMethodField()
    courriel = serializers.SerializerMethodField()
    date_maj = serializers.SerializerMethodField()
    horaires_ouverture = serializers.SerializerMethodField()
    id = serializers.SerializerMethodField()
    labels_autres = serializers.SerializerMethodField()
    latitude = serializers.SerializerMethodField()
    lien_source = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    nom = serializers.SerializerMethodField()
    presentation_detail = serializers.SerializerMethodField()
    presentation_resume = serializers.SerializerMethodField()
    rna = serializers.SerializerMethodField()
    siret = serializers.SerializerMethodField()
    siret = serializers.SerializerMethodField()
    parent_siret = serializers.SerializerMethodField()
    site_web = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()
    telephone = serializers.SerializerMethodField()
    thematiques = serializers.SerializerMethodField()
    typologie = serializers.SerializerMethodField()

    class Meta:
        model = Structure

        fields = [
            "accessibilite",
            "adresse",
            "antenne",
            "code_insee",
            "code_postal",
            "commune",
            "complement_adresse",
            "courriel",
            "date_maj",
            "description",
            "horaires_ouverture",
            "id",
            "labels_autres",
            "latitude",
            "lien_source",
            "longitude",
            "nom",
            "presentation_detail",
            "presentation_resume",
            "reseaux_porteurs",
            "rna",
            "siret",
            "parent_siret",
            "site_web",
            "source",
            "telephone",
            "thematiques",
            "typologie",
        ]

    def get_accessibilite(self, obj):
        return obj.accesslibre_url or None

    def get_adresse(self, obj):
        return obj.address1 or None

    def get_antenne(self, obj) -> bool:
        return obj.parent_id is not None

    def get_code_insee(self, obj):
        return obj.city_code or None

    def get_code_postal(self, obj):
        return obj.postal_code or None

    def get_commune(self, obj):
        return obj.city or None

    def get_complement_adresse(self, obj):
        return obj.address2 or None

    def get_courriel(self, obj):
        return obj.email or None

    def get_date_maj(self, obj):
        return obj.modification_date or None

    def get_horaires_ouverture(self, obj) -> str:
        return obj.opening_hours or None

    def get_id(self, obj):
        return str(obj.id)

    def get_labels_autres(self, obj):
        return obj.other_labels

    def get_latitude(self, obj):
        return obj.latitude

    def get_lien_source(self, obj) -> str:
        return obj.get_frontend_url()

    def get_longitude(self, obj):
        return obj.longitude

    def get_nom(self, obj):
        return obj.name or None

    def get_presentation_detail(self, obj):
        return obj.description or None

    def get_presentation_resume(self, obj):
        # les structures n'ont plus de résumé distinct de leur description
        return None

    def get_rna(self, obj):
        return None

    def get_siret(self, obj):
        return obj.siret or None

    def get_parent_siret(self, obj) -> str:
        return obj.parent.siret if obj.parent else None

    def get_site_web(self, obj):
        return obj.url or None

    def get_source(self, obj):
        return obj.source.value if obj.source else None

    def get_telephone(self, obj):
        return obj.phone or None

    def get_thematiques(self, obj):
        # Les thématiques sont portées par les services
        return None

    def get_typologie(self, obj):
        return obj.typology


class ServiceSerializer(serializers.ModelSerializer):
    id = serializers.SerializerMethodField()
    structure_id = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()
    nom = serializers.SerializerMethodField()
    presentation_resume = serializers.SerializerMethodField()
    presentation_detail = serializers.SerializerMethodField()
    description = serializers.ReadOnlyField()
    types = serializers.SerializerMethodField()
    thematiques = serializers.SerializerMethodField()
    prise_rdv = serializers.SerializerMethodField()
    frais = serializers.SerializerMethodField()
    frais_autres = serializers.SerializerMethodField()
    publics = serializers.SerializerMethodField()
    publics_precisions = serializers.SerializerMethodField()
    pre_requis = serializers.SerializerMethodField()
    cumulable = serializers.SerializerMethodField()
    justificatifs = serializers.SerializerMethodField()
    formulaire_en_ligne = serializers.SerializerMethodField()
    commune = serializers.SerializerMethodField()
    code_postal = serializers.SerializerMethodField()
    code_insee = serializers.SerializerMethodField()
    adresse = serializers.SerializerMethodField()
    complement_adresse = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    latitude = serializers.SerializerMethodField()
    recurrence = serializers.SerializerMethodField()
    horaires_accueil = serializers.ReadOnlyField()
    date_creation = serializers.SerializerMethodField()
    date_maj = serializers.SerializerMethodField()
    date_suspension = serializers.SerializerMethodField()
    lien_source = serializers.SerializerMethodField()
    telephone = serializers.SerializerMethodField()
    courriel = serializers.SerializerMethodField()
    contact_nom_prenom = serializers.SerializerMethodField()
    contact_public = serializers.SerializerMethodField()
    modes_accueil = serializers.SerializerMethodField()
    zone_diffusion_type = serializers.SerializerMethodField()
    zone_diffusion_code = serializers.SerializerMethodField()
    zone_diffusion_nom = serializers.SerializerMethodField()
    modes_orientation_accompagnateur = serializers.SerializerMethodField()
    modes_orientation_accompagnateur_autres = serializers.SerializerMethodField()
    modes_orientation_beneficiaire = serializers.SerializerMethodField()
    modes_orientation_beneficiaire_autres = serializers.SerializerMethodField()
    modes_mobilisation = serializers.SerializerMethodField()
    mobilisable_par = serializers.ReadOnlyField(source="mobilisable_by")
    mobilisation_precisions = serializers.ReadOnlyField(source="mobilisation_details")
    lien_mobilisation = serializers.SerializerMethodField()
    zone_eligibilite = serializers.SerializerMethodField()
    conditions_acces = serializers.ReadOnlyField()
    temps_passe_duree_hebdomadaire = serializers.SerializerMethodField()
    temps_passe_semaines = serializers.SerializerMethodField()
    labels_financement = serializers.SerializerMethodField()
    documents_a_completer = serializers.SerializerMethodField()
    formulaire_en_ligne_a_completer = serializers.SerializerMethodField()

    class Meta:
        model = Service

        fields = [
            "adresse",
            "code_insee",
            "code_postal",
            "commune",
            "complement_adresse",
            "contact_nom_prenom",
            "contact_public",
            "courriel",
            "cumulable",
            "date_creation",
            "date_maj",
            "date_suspension",
            "description",
            "documents_a_completer",
            "formulaire_en_ligne",
            "formulaire_en_ligne_a_completer",
            "frais_autres",
            "frais",
            "id",
            "justificatifs",
            "labels_financement",
            "latitude",
            "lien_source",
            "longitude",
            "modes_accueil",
            "nom",
            "pre_requis",
            "presentation_detail",
            "presentation_resume",
            "prise_rdv",
            "publics",
            "publics_precisions",
            "recurrence",
            "horaires_accueil",
            "source",
            "structure_id",
            "telephone",
            "thematiques",
            "types",
            "zone_diffusion_code",
            "zone_diffusion_nom",
            "zone_diffusion_type",
            "zone_eligibilite",
            "conditions_acces",
            "modes_orientation_accompagnateur",
            "modes_orientation_accompagnateur_autres",
            "modes_orientation_beneficiaire",
            "modes_orientation_beneficiaire_autres",
            "modes_mobilisation",
            "mobilisable_par",
            "mobilisation_precisions",
            "lien_mobilisation",
            "temps_passe_duree_hebdomadaire",
            "temps_passe_semaines",
        ]

    def get_id(self, obj):
        return str(obj.id)

    def get_structure_id(self, obj):
        return str(obj.structure_id)

    def get_source(self, obj):
        return obj.source.value if obj.source else None

    def get_nom(self, obj):
        return obj.name

    def get_presentation_resume(self, obj):
        return obj.short_desc or None

    def get_presentation_detail(self, obj):
        return obj.full_desc or None

    def get_types(self, obj):
        return [obj.kind] if obj.kind else []

    def get_thematiques(self, obj):
        scats = [scat.value for scat in obj.subcategories.all()]
        return [scat for scat in scats if not scat.endswith("--autre")]

    def get_prise_rdv(self, obj):
        return obj.appointment_link

    def get_frais(self, obj):
        return obj.fee_condition.value if obj.fee_condition else None

    def get_frais_autres(self, obj):
        return obj.fee_details or None

    def get_publics(self, obj):
        # Export data·inclusion uniquement : une liste vide (aucune restriction) ou la
        # totalité du référentiel se traduisent en « tous-publics ». Seul endroit où Dora
        # réintroduit `tous-publics` ; partout ailleurs l'absence de restriction reste [].
        specific_publics = {p.value for p in DiPublic} - {DiPublic.TOUS_PUBLICS.value}
        all_publics = normalize_publics(obj.publics)
        if not all_publics or set(all_publics) >= specific_publics:
            return [DiPublic.TOUS_PUBLICS.value]
        return all_publics

    def get_publics_precisions(self, obj):
        return obj.publics_precisions

    def get_pre_requis(self, obj):
        return [c.name for c in obj.requirements.all()]

    def get_cumulable(self, obj):
        return obj.is_cumulative

    def get_justificatifs(self, obj):
        return [c.name for c in obj.credentials.all()]

    def get_formulaire_en_ligne(self, obj):
        coach_orientation_mode_values = set(
            m.value for m in obj.coach_orientation_modes.all()
        )
        beneficiaries_access_mode_values = set(
            m.value for m in obj.beneficiaries_access_modes.all()
        )
        if "completer-le-formulaire-dadhesion" in coach_orientation_mode_values:
            return obj.coach_orientation_modes_external_form_link
        elif "completer-le-formulaire-dadhesion" in beneficiaries_access_mode_values:
            return obj.beneficiaries_access_modes_external_form_link
        elif obj.is_dora_form_activated():
            return obj.get_dora_form_url()
        return obj.online_form if obj.online_form else None

    def get_commune(self, obj):
        return obj.city if obj.city else None

    def get_code_postal(self, obj):
        return obj.postal_code if obj.postal_code else None

    def get_code_insee(self, obj):
        return obj.city_code if obj.city_code else None

    def get_adresse(self, obj):
        return obj.address1 if obj.address1 else None

    def get_complement_adresse(self, obj):
        return obj.address2 if obj.address2 else None

    def get_longitude(self, obj):
        return obj.geom.x if obj.geom else None

    def get_latitude(self, obj):
        return obj.geom.y if obj.geom else None

    def get_recurrence(self, obj):
        return obj.recurrence if obj.recurrence else None

    def get_date_creation(self, obj):
        return obj.publication_date if obj.publication_date else None

    def get_date_maj(self, obj):
        return obj.modification_date or None

    def get_date_suspension(self, obj):
        return obj.suspension_date if obj.suspension_date else None

    def get_lien_source(self, obj):
        return obj.get_frontend_url()

    def get_telephone(self, obj):
        return obj.contact_phone

    def get_courriel(self, obj):
        return obj.contact_email

    def get_contact_nom_prenom(self, obj):
        return obj.contact_name

    def get_contact_public(self, obj):
        return obj.is_contact_info_public

    def get_modes_accueil(self, obj):
        return [k.value for k in obj.location_kinds.all()]

    def get_zone_diffusion_type(self, obj):
        if obj.diffusion_zone_type == "city":
            return "commune"
        if obj.diffusion_zone_type == "epci":
            return "epci"
        if obj.diffusion_zone_type == "department":
            return "departement"
        if obj.diffusion_zone_type == "region":
            return "region"
        if obj.diffusion_zone_type == "country":
            return "pays"

    def get_zone_diffusion_code(self, obj):
        return obj.diffusion_zone_details

    def get_zone_diffusion_nom(self, obj):
        return obj.get_diffusion_zone_details_display()

    def get_modes_orientation_accompagnateur(self, obj):
        mapping = {
            # "formulaire-dora" n'est pas une valeur valide pour DI,
            # on la remplace donc par "completer-le-formulaire-dadhesion"
            "formulaire-dora": "completer-le-formulaire-dadhesion",
        }
        return [
            mapping.get(mode.value, mode.value)
            for mode in obj.coach_orientation_modes.all()
        ]

    def get_modes_orientation_accompagnateur_autres(self, obj):
        return obj.coach_orientation_modes_other

    def get_modes_orientation_beneficiaire(self, obj):
        # Pas de mapping nécessaire
        return [m.value for m in obj.beneficiaries_access_modes.all()]

    def get_modes_orientation_beneficiaire_autres(self, obj):
        return obj.beneficiaries_access_modes_other

    def get_temps_passe_duree_hebdomadaire(self, obj):
        return obj.duration_weekly_hours

    def get_temps_passe_semaines(self, obj):
        return obj.duration_weeks

    def get_labels_financement(self, obj):
        return sorted(label.label for label in obj.funding_labels.all())

    def get_documents_a_completer(self, obj):
        return [
            {"nom": fichier.rsplit("/", 1)[-1], "fichier": fichier}
            for fichier in obj.forms
        ]

    def get_formulaire_en_ligne_a_completer(self, obj):
        return obj.online_form or None

    def get_zone_eligibilite(self, obj):
        if obj.zone_eligibilite == []:
            return ["france"]
        return obj.zone_eligibilite

    def get_modes_mobilisation(self, obj):
        mobilisation_modes = set(obj.mobilisation_modes or [])

        if self._lien_mobilisation(obj):
            mobilisation_modes.add(MOBILISATION_LINK_MODE)

        return sorted(mobilisation_modes) or None

    def get_lien_mobilisation(self, obj):
        return self._lien_mobilisation(obj)

    def _lien_mobilisation(self, obj):
        if not hasattr(obj, "_cached_lien_mobilisation"):
            if (
                obj.is_orientable()
                and obj.is_dora_form_activated()
                and not obj.mobilisation_link
            ):
                obj._cached_lien_mobilisation = obj.get_emplois_form_url()
            else:
                obj._cached_lien_mobilisation = obj.mobilisation_link

        return obj._cached_lien_mobilisation
