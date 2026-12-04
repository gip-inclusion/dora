import logging
import textwrap
from datetime import timedelta

import requests
from data_inclusion.schema.v1 import (
    Categorie,
    Frais,
    ModeAccueil,
    ModeMobilisation,
    PersonneMobilisatrice,
    Thematique,
    TypeService,
)
from data_inclusion.schema.v1 import Public as DIPublic
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.storage import default_storage
from django.utils.timezone import now
from rest_framework import exceptions, serializers
from rest_framework.exceptions import ValidationError
from rest_framework.relations import PrimaryKeyRelatedField
from storages.utils import clean_name

import dora.data_inclusion.client
from dora.core.uploads import structure_document_prefix
from dora.core.utils import code_insee_to_code_dept
from dora.decoupage_administratif.models import AdminDivisionType
from dora.decoupage_administratif.utils import get_zone_eligibilite_choices
from dora.services.enums import ServiceStatus
from dora.services.utils import (
    get_emplois_service_uid,
    get_kinds_labels,
    normalize_publics,
)
from dora.structures.models import Structure, StructureMember

from .models import (
    AccessCondition,
    BeneficiaryAccessMode,
    Bookmark,
    CoachOrientationMode,
    Credential,
    FundingLabel,
    LocationKind,
    Requirement,
    SavedSearch,
    Service,
    ServiceCategory,
    ServiceFee,
    ServiceModel,
    ServiceSubCategory,
    UpdateFrequency,
)

logger = logging.getLogger(__name__)


class CreatablePrimaryKeyRelatedField(PrimaryKeyRelatedField):
    def __init__(self, **kwargs):
        self.max_length = kwargs.pop("max_length", None)
        super().__init__(**kwargs)

    def use_pk_only_optimization(self):
        return True

    def to_internal_value(self, data):
        if isinstance(data, int):
            return super().to_internal_value(data)

        # If we receive a string instead of a primary key, search
        # by value, and create a new object if not found

        name = data.strip()
        if name == "":
            raise DjangoValidationError("Cette valeur est vide")

        if self.max_length is not None and len(name) > self.max_length:
            raise DjangoValidationError(
                f"Cette valeur doit avoir moins de {self.max_length} caractères"
            )

        if self.root.instance:
            structure = self.root.instance.structure
        else:
            structure_slug = self.root.initial_data["structure"]
            structure = Structure.objects.get(slug=structure_slug)
        if not structure:
            raise DjangoValidationError("La structure ne peut pas être vide")
        queryset = self.queryset

        # find if it already exists in the same structure
        obj = queryset.filter(name=name, structure=structure).first()
        if not obj:
            # then in the global repository
            obj = queryset.filter(name=name, structure=None).first()
        if not obj:
            # otherwise create it
            obj = queryset.create(name=name, structure=structure)
        return obj


# On veut sérialiser le nom du champ pour les valeurs spécifiques à une
# structure, puisque l'utilisateur ne pourra pas la retrouver sur le frontend
# TODO: a simplifier: ça devrait devenir le mécanisme général, même pour
# sérialiser les services. Peut-être qu'on pourrait même toujours sérialiser directement
# les chaines au lieu des ids.
class ModelCreatablePrimaryKeyRelatedField(CreatablePrimaryKeyRelatedField):
    def to_representation(self, value):
        return value.name if value.structure else value.id


# Marqueur v1 du formulaire Dora, et mode v2 qu'il remplace (cf. `_validate_dora_form`).
DORA_FORM = "formulaire-dora"
MOBILISATION_LINK_MODE = ModeMobilisation.UTILISER_LIEN_MOBILISATION.value


class StructureSerializer(serializers.ModelSerializer):
    has_admin = serializers.SerializerMethodField()
    num_services = serializers.SerializerMethodField()

    class Meta:
        model = Structure
        fields = [
            "address1",
            "address2",
            "city",
            "department",
            "has_admin",
            "name",
            "num_services",
            "postal_code",
            "siret",
            "slug",
            "url",
            "phone",
            "email",
            "opening_hours",
            "no_dora_form",
        ]
        read_only_fields = [
            "city",
            "department",
        ]

    def get_has_admin(self, structure):
        return structure.has_admin()

    def get_num_services(self, structure):
        return structure.get_num_visible_services(self.context["request"].user)


def _get_diffusion_zone_type_display(obj):
    return (
        AdminDivisionType(obj.diffusion_zone_type).label
        if obj.diffusion_zone_type
        else ""
    )


def _get_update_frequency_display(obj):
    return UpdateFrequency(obj.update_frequency).label if obj.update_frequency else ""


class ServiceSerializer(serializers.ModelSerializer):
    is_available = serializers.SerializerMethodField()
    forms_info = serializers.SerializerMethodField()
    structure = serializers.SlugRelatedField(
        queryset=Structure.objects.all(), slug_field="slug"
    )
    structure_info = StructureSerializer(source="structure", read_only=True)
    kind = serializers.ChoiceField(
        choices=TypeService,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    kind_display = serializers.SerializerMethodField()
    categories = serializers.SlugRelatedField(
        slug_field="value",
        queryset=ServiceCategory.objects.all(),
        many=True,
        required=False,
    )
    categories_display = serializers.SlugRelatedField(
        source="categories", slug_field="label", many=True, read_only=True
    )
    subcategories = serializers.SlugRelatedField(
        slug_field="value",
        queryset=ServiceSubCategory.objects.all(),
        many=True,
        required=False,
    )
    subcategories_display = serializers.SlugRelatedField(
        source="subcategories", slug_field="label", many=True, read_only=True
    )
    funding_labels = serializers.SlugRelatedField(
        slug_field="value",
        queryset=FundingLabel.objects.all(),
        many=True,
        required=False,
    )
    funding_labels_display = serializers.SlugRelatedField(
        source="funding_labels", slug_field="label", many=True, read_only=True
    )
    access_conditions = CreatablePrimaryKeyRelatedField(
        many=True,
        queryset=AccessCondition.objects.all(),
        max_length=140,
        required=False,
    )
    access_conditions_display = serializers.SerializerMethodField()
    publics = serializers.ListField(
        child=serializers.ChoiceField(
            choices=[
                p.value for p in DIPublic if p.value != DIPublic.TOUS_PUBLICS.value
            ]
        ),
        required=False,
    )
    publics_display = serializers.SerializerMethodField()
    requirements = CreatablePrimaryKeyRelatedField(
        many=True,
        queryset=Requirement.objects.all(),
        max_length=140,
        required=False,
    )
    requirements_display = serializers.SerializerMethodField()
    credentials = CreatablePrimaryKeyRelatedField(
        many=True,
        queryset=Credential.objects.all(),
        max_length=140,
        required=False,
    )
    credentials_display = serializers.SerializerMethodField()
    location_kinds = serializers.SlugRelatedField(
        slug_field="value",
        queryset=LocationKind.objects.all(),
        many=True,
        required=False,
    )
    location_kinds_display = serializers.SlugRelatedField(
        source="location_kinds", slug_field="label", many=True, read_only=True
    )
    diffusion_zone_type_display = serializers.SerializerMethodField()
    diffusion_zone_details_display = serializers.SerializerMethodField()
    beneficiaries_access_modes = serializers.SlugRelatedField(
        slug_field="value",
        queryset=BeneficiaryAccessMode.objects.all(),
        many=True,
        required=False,
    )
    beneficiaries_access_modes_display = serializers.SlugRelatedField(
        source="beneficiaries_access_modes",
        slug_field="label",
        many=True,
        read_only=True,
    )
    coach_orientation_modes = serializers.SlugRelatedField(
        slug_field="value",
        queryset=CoachOrientationMode.objects.all(),
        many=True,
        required=False,
    )
    coach_orientation_modes_display = serializers.SlugRelatedField(
        source="coach_orientation_modes", slug_field="label", many=True, read_only=True
    )
    mobilisation_modes_display = serializers.SerializerMethodField()
    mobilisable_by_display = serializers.SerializerMethodField()
    department = serializers.SerializerMethodField()
    can_write = serializers.SerializerMethodField()
    has_already_been_unpublished = serializers.SerializerMethodField()

    model_changed = serializers.SerializerMethodField()
    model_name = serializers.SerializerMethodField()
    model = serializers.SlugRelatedField(
        queryset=ServiceModel.objects.all(),
        slug_field="slug",
        required=False,
        allow_null=True,
    )

    fee_condition = serializers.SlugRelatedField(
        queryset=ServiceFee.objects.all(),
        slug_field="value",
        required=False,
        allow_null=True,
    )

    update_frequency_display = serializers.SerializerMethodField()

    update_needed = serializers.SerializerMethodField()

    is_orientable_ft_service = serializers.SerializerMethodField()

    zone_eligibilite_display = serializers.SerializerMethodField()

    short_desc = serializers.CharField(source="short_description", read_only=True)

    emplois_uid = serializers.SerializerMethodField()

    class Meta:
        model = Service

        fields = [
            "access_conditions",
            "access_conditions_display",
            "address1",
            "address2",
            "address_line",
            "beneficiaries_access_modes",
            "beneficiaries_access_modes_display",
            "beneficiaries_access_modes_external_form_link",
            "beneficiaries_access_modes_external_form_link_text",
            "beneficiaries_access_modes_other",
            "can_write",
            "categories",
            "categories_display",
            "city",
            "city_code",
            "coach_orientation_modes",
            "coach_orientation_modes_display",
            "coach_orientation_modes_external_form_link",
            "coach_orientation_modes_external_form_link_text",
            "coach_orientation_modes_other",
            "conditions_acces",
            "mobilisation_modes",
            "mobilisation_modes_display",
            "mobilisable_by",
            "mobilisable_by_display",
            "mobilisation_details",
            "mobilisation_link",
            "publics",
            "publics_display",
            "publics_precisions",
            "contact_info_filled",
            "contact_email",
            "contact_name",
            "contact_phone",
            "creation_date",
            "credentials",
            "credentials_display",
            "department",
            "diffusion_zone_details",
            "diffusion_zone_details_display",
            "diffusion_zone_type",
            "diffusion_zone_type_display",
            "duration_weekly_hours",
            "duration_weeks",
            "emplois_uid",
            "fee_condition",
            "fee_details",
            "forms",
            "forms_info",
            "full_desc",
            "description",
            "funding_labels",
            "funding_labels_display",
            "geom",
            "has_already_been_unpublished",
            "is_available",
            "is_contact_info_public",
            "is_cumulative",
            "is_model",
            "is_orientable",
            "kind",
            "kind_display",
            "location_kinds",
            "location_kinds_display",
            "model",
            "model_changed",
            "model_name",
            "modification_date",
            "name",
            "online_form",
            "postal_code",
            "publication_date",
            "qpv_or_zrr",
            "recurrence",
            "horaires_accueil",
            "remote_url",
            "requirements",
            "requirements_display",
            "short_desc",
            "slug",
            "status",
            "structure",
            "structure",
            "structure_info",
            "subcategories",
            "subcategories_display",
            "suspension_date",
            "update_frequency",
            "update_frequency_display",
            "update_needed",
            "is_orientable_ft_service",
            "zone_eligibilite",
            "zone_eligibilite_display",
        ]
        read_only_fields = [
            "city",
            "is_model",
        ]
        lookup_field = "slug"

    def get_category(self, obj):
        # On n'utilise volontairement pas .first() ici pour éviter une requete supplémentaire
        # (obj.categories est caché via un prefetch_related)
        cats = obj.categories.all()
        return cats[0].value if cats else ""

    def get_category_display(self, obj):
        # On n'utilise volontairement pas .first() ici pour éviter une requete supplémentaire
        # (obj.categories est caché via un prefetch_related)
        cats = obj.categories.all()
        return cats[0].label if cats else ""

    def get_kind_display(self, obj):
        return TypeService(obj.kind).label if obj.kind else None

    def get_is_available(self, obj):
        return True

    def get_has_already_been_unpublished(self, obj):
        # Note : on ne peut pas se baser sur le `new_status` car les services
        # fraîchement publiés ne deviendront plus éligibles au formulaire Tally...
        return obj.status_history_item.filter(
            previous_status=ServiceStatus.PUBLISHED
        ).exists()

    def get_forms_info(self, obj):
        forms = [{"name": form, "url": default_storage.url(form)} for form in obj.forms]
        return forms

    def get_diffusion_zone_type_display(self, obj):
        return _get_diffusion_zone_type_display(obj)

    def get_diffusion_zone_details_display(self, obj):
        return obj.get_diffusion_zone_details_display()

    def get_access_conditions_display(self, obj):
        return [item.name for item in obj.access_conditions.all()]

    def get_publics_display(self, obj):
        return [DIPublic(public).label for public in obj.publics]

    def get_mobilisation_modes_display(self, obj):
        if not obj.mobilisation_modes:
            return None
        return [
            ModeMobilisation(mode).label
            for mode in sorted(
                obj.mobilisation_modes, key=lambda value: ModeMobilisation(value).label
            )
        ]

    def get_mobilisable_by_display(self, obj):
        if not obj.mobilisable_by:
            return None
        return [
            PersonneMobilisatrice(value).label
            for value in sorted(
                obj.mobilisable_by, key=lambda value: PersonneMobilisatrice(value).label
            )
        ]

    def get_requirements_display(self, obj):
        return [item.name for item in obj.requirements.all()]

    def get_credentials_display(self, obj):
        return [item.name for item in obj.credentials.all()]

    def get_department(self, obj):
        code = obj.city_code
        return code_insee_to_code_dept(code)

    def get_can_write(self, obj):
        user = self.context.get("request").user
        return obj.can_write(user)

    def get_zone_eligibilite_display(self, obj):
        return get_zone_eligibilite_choices(obj.zone_eligibilite)

    def validate_status(self, value):
        # Les suggestions venaient de la fonctionnalité de suggestion de services,
        # retirée (#544) : plus aucun parcours n’en crée. Comme seules les suggestions
        # peuvent être supprimées (cf. `ServicePermission`), accepter ce statut
        # permettrait de contourner cette règle.
        if value == ServiceStatus.SUGGESTION and (
            self.instance is None or self.instance.status != ServiceStatus.SUGGESTION
        ):
            raise serializers.ValidationError(
                "Le statut suggestion n’est plus utilisable."
            )
        return value

    def validate(self, data):
        user = self.context.get("request").user
        structure = data.get("structure") or self.instance.structure

        # Un service sans type saisi est un service sans type : le formulaire envoie une
        # chaîne vide, la base attend un NULL.
        # `ChoiceField` restitue le membre d'énumération, pas la chaîne : on le réduit ici,
        # sinon l'instance en mémoire et celle relue en base ne donneraient pas la même
        # empreinte de synchronisation (`update_sync_checksum` hache des `repr()`), et toutes
        # les copies d'un modèle passeraient en « modèle modifié » à sa première édition.
        if "kind" in data:
            data["kind"] = str(data["kind"]) if data["kind"] else None

        if structure.no_dora_form() and "coach_orientation_modes" in data:
            data["coach_orientation_modes"] = [
                mode
                for mode in data["coach_orientation_modes"]
                if mode.value != DORA_FORM
            ]

        self._validate_dora_form(data)

        user_structures = StructureMember.objects.filter(user_id=user.id).values_list(
            "structure_id", flat=True
        )

        if "structure" in data:
            # Déplacer un service ferait suivre ses orientations reçues (et les données
            # des bénéficiaires) vers la nouvelle structure : interdit après création.
            if (
                self.instance is not None
                and data["structure"] != self.instance.structure
            ):
                raise serializers.ValidationError(
                    {
                        "structure": "La structure d’un service existant ne peut pas être modifiée."
                    }
                )
            if not data["structure"].can_edit_services(user):
                raise exceptions.PermissionDenied()

        if "forms" in data:
            self._validate_forms(data, structure)

        if "access_conditions" in data:
            self._validate_custom_choice(
                "access_conditions", data, user, user_structures, structure
            )

        if "requirements" in data:
            self._validate_custom_choice(
                "requirements", data, user, user_structures, structure
            )

        if "credentials" in data:
            self._validate_custom_choice(
                "credentials", data, user, user_structures, structure
            )

        # Les publics forment un ensemble, pas une séquence : on les normalise (dédoublonnés,
        # rangés dans l'ordre du référentiel) pour qu'un simple changement d'ordre de saisie
        # ne fasse pas diverger l'empreinte de synchronisation, l'historique de modification
        # et le diff « modèle modifié » côté front.
        if "publics" in data:
            data["publics"] = normalize_publics(data["publics"])

        return data

    def _validate_forms(self, data, structure):
        # Chaque clé de `forms` est signée à la lecture (cf. `get_forms_info`) : on
        # n'accepte que les documents déposés par la structure, ceux déjà présents
        # (données historiques comprises) et ceux du modèle d'origine.
        # Le stockage normalise la clé avant de la signer (`clean_name` : `..`, `\`…) :
        # `{prefix}../{autre}/…` passerait le test de préfixe mais désignerait le
        # document d'une autre structure.
        prefix = structure_document_prefix(structure.pk)
        allowed = self._allowed_forms(data)
        if any(
            key not in allowed
            and (clean_name(key) != key or not key.startswith(prefix))
            for key in data["forms"]
        ):
            raise serializers.ValidationError(
                {"forms": "Chaque document doit avoir été déposé par la structure."}
            )

    def _allowed_forms(self, data):
        """Clés admises bien que déposées hors de la structure."""
        allowed = set(self.instance.forms) if self.instance else set()
        # Le modèle suivi jusqu'ici, même si la requête désynchronise le service
        if self.instance and self.instance.model:
            allowed |= set(self.instance.model.forms)
        if model := data.get("model"):
            allowed |= set(model.forms)
        return allowed

    # Le formulaire Dora n'a pas d'équivalent en v2 : `utiliser-lien-mobilisation`
    # suppose un lien publiable, et data·inclusion rejette ce mode sans
    # `lien_mobilisation`. La préférence de l'utilisateur est donc portée par
    # `formulaire-dora` (v1), tandis que `mobilisation_modes` et `mobilisation_link`
    # restent toujours valides pour data·inclusion.
    def _validate_dora_form(self, data):
        if (
            not {
                "coach_orientation_modes",
                "mobilisation_modes",
                "mobilisation_link",
            }
            & data.keys()
        ):
            return

        if "coach_orientation_modes" in data:
            coach_modes = data["coach_orientation_modes"]
        elif self.instance:
            coach_modes = self.instance.coach_orientation_modes.all()
        else:
            coach_modes = []
        uses_dora_form = any(mode.value == DORA_FORM for mode in coach_modes)

        if "mobilisation_modes" in data:
            mobilisation_modes = data["mobilisation_modes"] or []
        else:
            mobilisation_modes = (
                self.instance.mobilisation_modes if self.instance else None
            ) or []

        if "mobilisation_link" in data:
            mobilisation_link = data["mobilisation_link"]
        else:
            mobilisation_link = (
                self.instance.mobilisation_link if self.instance else None
            )

        if uses_dora_form:
            data["mobilisation_modes"] = [
                mode for mode in mobilisation_modes if mode != MOBILISATION_LINK_MODE
            ]
            data["mobilisation_link"] = None
        elif MOBILISATION_LINK_MODE in mobilisation_modes and not mobilisation_link:
            # Sans formulaire Dora, le mode n'a de sens qu'avec un lien personnalisé :
            # c'est le seul choix proposé aux structures sans formulaire Dora.
            raise ValidationError(
                {"mobilisation_link": "Information requise"},
                "missing_mobilisation_link",
            )

    # Pendant de `_validate_dora_form` : le mode est réinjecté à la lecture pour que
    # le formulaire d'édition affiche la case cochée, sans jamais être stocké.
    def to_representation(self, instance):
        data = super().to_representation(instance)

        if "mobilisation_modes" not in data or "coach_orientation_modes" not in data:
            return data
        if DORA_FORM not in (data["coach_orientation_modes"] or []):
            return data

        modes = data["mobilisation_modes"] or []
        if MOBILISATION_LINK_MODE not in modes:
            data["mobilisation_modes"] = [*modes, MOBILISATION_LINK_MODE]
            labels = data.get("mobilisation_modes_display") or []
            # même tri que `get_mobilisation_modes_display`, par libellé
            data["mobilisation_modes_display"] = sorted(
                [*labels, ModeMobilisation(MOBILISATION_LINK_MODE).label]
            )

        return data

    def _validate_custom_choice(self, field, data, user, user_structures, structure):
        values = data[field]
        for val in values:
            if val.structure_id is not None and val.structure_id != structure.id:
                raise ValidationError(
                    {field: "Ce choix n'est pas disponible dans cette structure"},
                    "unallowed_custom_choices_bad_struc",
                )

        return values

    def get_model_changed(self, object):
        if object.model:
            return object.model.sync_checksum != object.last_sync_checksum
        return None

    def get_model_name(self, object):
        if object.model:
            return object.model.name
        return None

    def get_update_frequency_display(self, obj):
        return _get_update_frequency_display(obj)

    def get_update_needed(self, object):
        return object.get_update_needed()

    def get_is_orientable_ft_service(self, obj):
        return obj.is_orientable_ft_service()

    def get_emplois_uid(self, obj):
        return get_emplois_service_uid(obj.pk)


class ServiceModelSerializer(ServiceSerializer):
    num_services = serializers.SerializerMethodField()
    access_conditions = ModelCreatablePrimaryKeyRelatedField(
        many=True,
        queryset=AccessCondition.objects.all(),
        max_length=140,
        required=False,
    )
    requirements = ModelCreatablePrimaryKeyRelatedField(
        many=True,
        queryset=Requirement.objects.all(),
        max_length=140,
        required=False,
    )
    credentials = ModelCreatablePrimaryKeyRelatedField(
        many=True,
        queryset=Credential.objects.all(),
        max_length=140,
        required=False,
    )
    funding_labels = serializers.SlugRelatedField(
        slug_field="value",
        queryset=FundingLabel.objects.all(),
        many=True,
        required=False,
    )
    funding_labels_display = serializers.SlugRelatedField(
        source="funding_labels", slug_field="label", many=True, read_only=True
    )

    class Meta:
        model = ServiceModel

        fields = [
            "access_conditions",
            "access_conditions_display",
            "beneficiaries_access_modes",
            "beneficiaries_access_modes_display",
            "beneficiaries_access_modes_external_form_link",
            "beneficiaries_access_modes_external_form_link_text",
            "beneficiaries_access_modes_other",
            "can_write",
            "categories",
            "categories_display",
            "coach_orientation_modes",
            "coach_orientation_modes_display",
            "coach_orientation_modes_external_form_link",
            "coach_orientation_modes_external_form_link_text",
            "coach_orientation_modes_other",
            "conditions_acces",
            "mobilisation_modes",
            "mobilisation_modes_display",
            "mobilisable_by",
            "mobilisable_by_display",
            "mobilisation_details",
            "mobilisation_link",
            "publics",
            "publics_display",
            "publics_precisions",
            "creation_date",
            "credentials",
            "credentials_display",
            "department",
            "duration_weekly_hours",
            "duration_weeks",
            "fee_condition",
            "fee_details",
            "forms",
            "forms_info",
            "funding_labels",
            "funding_labels_display",
            "full_desc",
            "description",
            "is_cumulative",
            "is_model",
            "kind",
            "kind_display",
            "modification_date",
            "name",
            "num_services",
            "online_form",
            "recurrence",
            "horaires_accueil",
            "requirements",
            "requirements_display",
            "short_desc",
            "slug",
            "structure",
            "structure_info",
            "subcategories",
            "subcategories_display",
            "suspension_date",
            "update_frequency",
        ]
        read_only_fields = [
            "is_model",
        ]
        lookup_field = "slug"

    def get_num_services(self, obj):
        return obj.copies.exclude(status=ServiceStatus.ARCHIVED).count()

    def _allowed_forms(self, data):
        allowed = super()._allowed_forms(data)
        # Création d'un modèle à partir d'un service, éventuellement dans une autre
        # structure : il reprend les documents du service source (cf.
        # `ModelViewSet.perform_create`).
        service_slug = self.initial_data.get("service")
        if self.instance is None and service_slug:
            service = Service.objects.filter(slug=service_slug).first()
            user = self.context["request"].user
            if service and service.structure.can_edit_services(user):
                allowed |= set(service.forms)
        return allowed


class AnonymousServiceSerializer(ServiceSerializer):
    contact_name = serializers.SerializerMethodField()
    contact_phone = serializers.SerializerMethodField()
    contact_email = serializers.SerializerMethodField()
    is_contact_info_public = serializers.SerializerMethodField()

    def get_contact_name(self, obj):
        return obj.contact_name if obj.is_contact_info_public else ""

    def get_contact_phone(self, obj):
        return obj.contact_phone if obj.is_contact_info_public else ""

    def get_contact_email(self, obj):
        return obj.contact_email if obj.is_contact_info_public else ""

    def get_is_contact_info_public(self, obj):
        return True if obj.is_contact_info_public else None


class StructureSerializerInList(StructureSerializer):
    class Meta:
        model = Structure
        fields = [
            "address1",
            "address2",
            "city",
            "department",
            "name",
            "postal_code",
            "siret",
            "slug",
            "url",
        ]
        read_only_fields = ["city", "department"]


class ServiceListSerializer(ServiceSerializer):
    structure_info = StructureSerializerInList(source="structure", read_only=True)

    diffusion_zone_type_display = serializers.SerializerMethodField()
    diffusion_zone_details_display = serializers.SerializerMethodField()

    class Meta:
        model = Service
        fields = [
            "categories_display",
            "city",
            "coach_orientation_modes",
            "department",
            "diffusion_zone_details_display",
            "diffusion_zone_type",
            "diffusion_zone_type_display",
            "model",
            "model_changed",
            "modification_date",
            "name",
            "postal_code",
            "short_desc",
            "slug",
            "status",
            "structure",
            "structure_info",
        ]
        read_only_fields = [
            "city",
        ]
        lookup_field = "slug"

    def get_diffusion_zone_type_display(self, obj):
        return _get_diffusion_zone_type_display(obj)

    def get_diffusion_zone_details_display(self, obj):
        return obj.get_diffusion_zone_details_display()


class FeedbackSerializer(serializers.Serializer):
    reasons = serializers.ListField(child=serializers.CharField())
    notify_support = serializers.BooleanField(required=False, default=False)
    details = serializers.CharField()


class SavedSearchSerializer(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        # Don't pass the 'fields' arg up to the superclass
        with_counts = kwargs.pop("with_new_services_count", None)

        # Instantiate the superclass normally
        super().__init__(*args, **kwargs)

        if not with_counts:
            self.fields.pop("new_services_count")

    category = serializers.SlugRelatedField(
        slug_field="value",
        queryset=ServiceCategory.objects.all(),
        required=False,
    )
    category_display = serializers.SlugRelatedField(
        source="category", slug_field="label", read_only=True
    )

    subcategories = serializers.SlugRelatedField(
        slug_field="value",
        queryset=ServiceSubCategory.objects.all(),
        many=True,
        required=False,
    )
    subcategories_display = serializers.SlugRelatedField(
        source="subcategories", slug_field="label", many=True, read_only=True
    )

    kinds = serializers.ListField(
        child=serializers.ChoiceField(choices=TypeService),
        required=False,
    )
    kinds_display = serializers.SerializerMethodField()

    fees = serializers.SlugRelatedField(
        slug_field="value",
        queryset=ServiceFee.objects.all(),
        many=True,
        required=False,
    )
    fees_display = serializers.SlugRelatedField(
        source="fees", slug_field="label", many=True, read_only=True
    )
    location_kinds = serializers.SlugRelatedField(
        slug_field="value",
        queryset=LocationKind.objects.all(),
        many=True,
        required=False,
    )
    location_kinds_display = serializers.SlugRelatedField(
        source="location_kinds", slug_field="label", many=True, read_only=True
    )
    funding_labels = serializers.SlugRelatedField(
        slug_field="value",
        queryset=FundingLabel.objects.all(),
        many=True,
        required=False,
    )
    funding_labels_display = serializers.SlugRelatedField(
        source="funding_labels", slug_field="label", many=True, read_only=True
    )

    new_services_count = serializers.SerializerMethodField()

    class Meta:
        model = SavedSearch
        fields = [
            "id",
            "category",
            "category_display",
            "city_code",
            "city_label",
            "creation_date",
            "fees",
            "fees_display",
            "frequency",
            "subcategories",
            "subcategories_display",
            "kinds",
            "kinds_display",
            "location_kinds",
            "location_kinds_display",
            "funding_labels",
            "funding_labels_display",
            "new_services_count",
        ]

    def get_kinds_display(self, obj):
        return get_kinds_labels(obj.kinds)

    def get_new_services_count(self, obj):
        return len(
            obj.get_recent_services(
                (now() - timedelta(days=settings.RECENT_SERVICES_CUTOFF_DAYS)).date()
            )
        )


class BookmarkListSerializer(serializers.ModelSerializer):
    slug = serializers.SerializerMethodField()
    is_di = serializers.SerializerMethodField()

    class Meta:
        model = Bookmark
        fields = ["id", "slug", "is_di", "creation_date"]

    def get_slug(self, obj):
        if obj.service_id:
            return obj.service.slug
        else:
            return obj.di_id

    def get_is_di(self, obj):
        return True if obj.di_id else False


class BookmarkSerializer(BookmarkListSerializer):
    service = serializers.SerializerMethodField()

    class Meta:
        model = Bookmark
        fields = [
            "id",
            "slug",
            "is_di",
            "creation_date",
            "service",
        ]

    def get_service(self, obj):
        service = obj.service
        if service:
            return {
                "structure_slug": obj.service.structure.slug,
                "structure_name": obj.service.structure.name,
                "postal_code": obj.service.postal_code,
                "city": obj.service.city,
                "name": obj.service.name,
                "shortDesc": obj.service.short_description,
                # ServiceSource n'est pas sérialisable en JSON
                "source": str(obj.service.source),
            }
        else:
            # note : pour pouvoir être mocké correctement,
            # le client D·I doit être importé avec le *même* chemin que
            # celui utilisé au moment du `patch`
            # (sinon, le mock échoue)
            di_client = dora.data_inclusion.di_client_factory()

            try:
                di_service = (
                    di_client.retrieve_service(id=obj.di_id)
                    if di_client is not None
                    else None
                )
            except requests.ConnectionError:
                return {}
            if di_service is None:
                return {}
            return {
                "structure_name": di_service["structure"]["nom"],
                "postal_code": di_service["code_postal"],
                "city": di_service["commune"],
                "name": di_service["nom"],
                "shortDesc": textwrap.shorten(
                    di_service["description"], width=200, placeholder="…"
                ),
                "source": di_service["source"],
            }


class SearchKeywordQuerySerializer(serializers.Serializer):
    q = serializers.CharField(required=False)
    code_commune = serializers.CharField(required=False)
    code_departement = serializers.CharField(required=False)
    code_region = serializers.CharField(required=False)
    lon = serializers.FloatField(required=False)
    lat = serializers.FloatField(required=False)
    modes_accueil = serializers.MultipleChoiceField(choices=ModeAccueil, required=False)
    publics = serializers.MultipleChoiceField(choices=DIPublic, required=False)
    cats = serializers.MultipleChoiceField(choices=Categorie, required=False)
    subs = serializers.MultipleChoiceField(choices=Thematique, required=False)
    types = serializers.MultipleChoiceField(choices=TypeService, required=False)
    frais = serializers.MultipleChoiceField(choices=Frais, required=False)
    page = serializers.IntegerField(min_value=1, required=False, default=1)

    def validate(self, attrs):
        fields_required = {
            "q",
            "code_commune",
            "code_departement",
            "code_region",
            "lon",
            "lat",
        }
        if not set(attrs) & fields_required:
            fields_ordered = [f for f in self.fields if f in fields_required]
            raise ValidationError(
                f"Au moins un champ doit être fourni, parmi {', '.join(fields_ordered)}."
            )
        lat = attrs.get("lat")
        lon = attrs.get("lon")
        if (lat is None) != (lon is None):
            missing, passed = ("lon", "lat") if lon is None else ("lat", "lon")
            raise ValidationError(
                f"Le champ {missing} est requis lorsque {passed} est fourni."
            )
        return attrs


class SearchResultSerializer(ServiceListSerializer):
    distance = serializers.SerializerMethodField()
    coordinates = serializers.SerializerMethodField()
    di_publics = serializers.SerializerMethodField()
    location_kinds = serializers.SerializerMethodField()
    search_score = serializers.FloatField(required=False)

    class Meta:
        model = Service
        fields = [
            "address1",
            "address2",
            "beneficiaries_access_modes",
            "city",
            "coach_orientation_modes",
            "coordinates",
            "diffusion_zone_type",
            "di_publics",
            "distance",
            "fee_condition",
            "funding_labels",
            "kind",
            "location_kinds",
            "modification_date",
            "name",
            "postal_code",
            "publication_date",
            "search_score",
            "short_desc",
            "slug",
            "status",
            "structure",
            "structure_info",
        ]

    def get_distance(self, obj):
        if obj.distance is None:
            return None
        # La distance peut être un objet Distance (GeoDjango) ou un nombre (DI)
        return obj.distance.km if hasattr(obj.distance, "km") else obj.distance

    def get_coordinates(self, obj):
        if obj.geom:
            return (obj.geom.x, obj.geom.y)

    def get_di_publics(self, obj):
        # Côté application/front, publics = restrictions ; une liste vide signifie
        # « aucune restriction » (tous publics). On n'inflate pas en `tous-publics`
        # (ça reste réservé à l'interface DI, cf. api/serializers.py).
        return obj.publics

    def get_location_kinds(self, obj):
        """
        On enlève le lieu d'accueil en présentiel si le service est à distance et que la distance
        est nulle pour que le frontend le considère comme un service purement à distance.
        """
        location_kind_values = [lk.value for lk in obj.location_kinds.all()]
        if (
            obj.distance is None
            and ModeAccueil.A_DISTANCE in location_kind_values
            and ModeAccueil.EN_PRESENTIEL in location_kind_values
        ):
            location_kind_values = [
                v for v in location_kind_values if v != ModeAccueil.EN_PRESENTIEL
            ]
        return location_kind_values


class FundingLabelSerializer(serializers.ModelSerializer):
    class Meta:
        model = FundingLabel
        fields = [
            "value",
            "label",
        ]
