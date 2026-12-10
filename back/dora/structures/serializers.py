from data_inclusion.schema.v1 import ReseauPorteur
from django.db import transaction
from django.db.models import BooleanField, Case, Count, Q, Value, When
from rest_framework import exceptions, serializers

from dora.core.utils import clean_and_shorten_description
from dora.data_inclusion.enums import TypologieStructure
from dora.services.enums import ServiceStatus
from dora.services.models import Service, ServiceModel
from dora.services.serializers import ServiceListSerializer
from dora.structures.emails import send_invitation_email
from dora.users.models import User

from .models import (
    Structure,
    StructureMember,
    StructurePutativeMember,
)


class StructureSerializer(serializers.ModelSerializer):
    typology_display = serializers.SerializerMethodField()
    # description raccourcie en texte brut, pour les meta descriptions du front
    short_description = serializers.SerializerMethodField()
    name = serializers.CharField(min_length=3, max_length=150)
    parent = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    can_edit_informations = serializers.SerializerMethodField()
    can_view_members = serializers.SerializerMethodField()
    can_edit_members = serializers.SerializerMethodField()
    can_edit_services = serializers.SerializerMethodField()

    is_member = serializers.SerializerMethodField()
    is_pending_member = serializers.SerializerMethodField()
    is_admin = serializers.SerializerMethodField()

    branches = serializers.SerializerMethodField()

    has_admin = serializers.SerializerMethodField()
    num_admins = serializers.SerializerMethodField()

    num_services = serializers.SerializerMethodField()
    services = serializers.SerializerMethodField()
    archived_services = serializers.SerializerMethodField()

    num_models = serializers.SerializerMethodField()
    models = serializers.SerializerMethodField()

    # typology, national_labels et other_labels ne sont conservés qu'en lecture, pour
    # audit : le rattachement à un réseau passe désormais par reseaux_porteurs.
    national_labels = serializers.SlugRelatedField(
        slug_field="value", many=True, read_only=True
    )
    reseaux_porteurs = serializers.ListField(
        child=serializers.ChoiceField(choices=[r.value for r in ReseauPorteur]),
        required=False,
        allow_empty=True,
        allow_null=True,
    )

    short_admin_names = serializers.SerializerMethodField()

    source = serializers.SerializerMethodField()

    parent_name = serializers.SerializerMethodField()
    parent_siret = serializers.SerializerMethodField()
    parent_slug = serializers.SerializerMethodField()

    class Meta:
        model = Structure
        fields = [
            "accesslibre_url",
            "address1",
            "address2",
            "ape",
            "archived_services",
            "branches",
            "can_edit_informations",
            "can_edit_members",
            "can_edit_services",
            "can_view_members",
            "city",
            "city_code",
            "code_safir_ft",
            "creation_date",
            "department",
            "description",
            "email",
            "has_admin",
            "has_been_edited",
            "is_admin",
            "is_member",
            "is_pending_member",
            "is_obsolete",
            "latitude",
            "longitude",
            "models",
            "modification_date",
            "name",
            "national_labels",
            "no_dora_form",
            "num_admins",
            "num_models",
            "num_services",
            "opening_hours",
            "other_labels",
            "parent",
            "parent_name",
            "parent_siret",
            "parent_slug",
            "phone",
            "postal_code",
            "quick_start_done",
            "reseaux_porteurs",
            "services",
            "short_admin_names",
            "short_description",
            "siret",
            "slug",
            "source",
            "typology",
            "typology_display",
            "url",
        ]
        lookup_field = "slug"
        read_only_fields = [
            "has_been_edited",
            "city",
            "department",
            "other_labels",
            "parent_name",
            "parent_slug",
            "parent_siret",
            "siret",
            "typology",
        ]

    def validate_reseaux_porteurs(self, value):
        return sorted(set(value or [])) or None

    def validate_is_obsolete(self, value):
        # La (dés)activation d'une structure est réservée à l'équipe DORA et aux
        # gestionnaires de territoire ; une valeur inchangée reste acceptée, le
        # formulaire d'édition renvoyant le champ.
        user = self.context["request"].user
        if (
            self.instance is not None
            and value != self.instance.is_obsolete
            and not (user.is_staff or self.instance.is_manager(user))
        ):
            raise exceptions.PermissionDenied(
                "La désactivation et la réactivation d’une structure sont réservées à l’équipe DORA et aux gestionnaires de territoire."
            )
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if "reseaux_porteurs" in data:
            data["reseaux_porteurs"] = data["reseaux_porteurs"] or []
        return data

    def get_short_description(self, obj):
        return clean_and_shorten_description(obj.description)

    def get_parent_name(self, obj):
        return obj.parent.name if obj.parent else None

    def get_parent_siret(self, obj):
        return obj.parent.siret if obj.parent else None

    def get_parent_slug(self, obj):
        return obj.parent.slug if obj.parent else None

    # TODO: utiliser !!numAdmins coté front pour se débarasser de cette methode
    def get_has_admin(self, obj):
        return obj.has_admin()

    def get_num_admins(self, obj):
        return obj.num_admins()

    def get_can_edit_informations(self, obj: Structure):
        user = self.context.get("request").user
        return obj.can_edit_informations(user)

    def get_can_view_members(self, obj: Structure):
        user = self.context.get("request").user
        return obj.can_view_members(user)

    def get_can_edit_members(self, obj: Structure):
        user = self.context.get("request").user
        return obj.can_edit_members(user)

    def get_can_edit_services(self, obj: Structure):
        user = self.context.get("request").user
        return obj.can_edit_services(user)

    def get_is_member(self, obj):
        user = self.context.get("request").user
        return obj.is_member(user)

    def get_is_pending_member(self, obj):
        user = self.context.get("request").user
        return obj.is_pending_member(user)

    def get_is_admin(self, obj):
        user = self.context.get("request").user
        return obj.is_admin(user)

    def get_typology_display(self, obj):
        return TypologieStructure[obj.typology].label if obj.typology else ""

    def get_num_services(self, structure):
        return structure.get_num_visible_services(self.context["request"].user)

    def get_services(self, obj):
        class StructureServicesSerializer(ServiceListSerializer):
            structure = serializers.SlugRelatedField(
                queryset=Structure.objects.all(),
                slug_field="slug",
                required=False,
            )

            class Meta:
                model = Service
                fields = [
                    "address1",
                    "address2",
                    "categories_display",
                    "city",
                    "city_code",
                    "coach_orientation_modes",
                    "contact_email",
                    "contact_name",
                    "contact_phone",
                    "department",
                    "diffusion_zone_details_display",
                    "diffusion_zone_type",
                    "diffusion_zone_type_display",
                    "is_available",
                    "is_cumulative",
                    "location_kinds",
                    "location_kinds_display",
                    "model",
                    "model_changed",
                    "model_name",
                    "modification_date",
                    "name",
                    "postal_code",
                    "postal_code",
                    "remote_url",
                    "short_desc",
                    "slug",
                    "status",
                    "structure",
                    "update_needed",
                    "zone_eligibilite_display",
                ]

            def to_representation(self, instance):
                data = super().to_representation(instance)
                # Contacts non publics : jamais exposés aux utilisateurs non connectés.
                if not (
                    instance.is_contact_info_public
                    or self.context["request"].user.is_authenticated
                ):
                    data.update(contact_name="", contact_email="", contact_phone="")
                return data

        user = self.context.get("request").user
        qs = obj.services.publicly_exposed()
        if obj.can_edit_services(user):
            qs = obj.services.active()

        qs = qs.filter(is_model=False)
        return StructureServicesSerializer(
            qs.select_related("structure", "model").prefetch_related(
                "categories", "location_kinds", "coach_orientation_modes"
            ),
            many=True,
            context=self.context,
        ).data

    def get_archived_services(self, obj):
        class StructureServicesSerializer(ServiceListSerializer):
            structure = serializers.SlugRelatedField(
                queryset=Structure.objects.all(),
                slug_field="slug",
                required=False,
            )

            class Meta:
                model = Service
                fields = [
                    "categories_display",
                    "city",
                    "department",
                    "diffusion_zone_details_display",
                    "diffusion_zone_type",
                    "diffusion_zone_type_display",
                    "is_available",
                    "location_kinds",
                    "model",
                    "model_changed",
                    "modification_date",
                    "name",
                    "postal_code",
                    "short_desc",
                    "slug",
                    "status",
                    "structure",
                    "update_needed",
                ]

        user = self.context.get("request").user
        qs = obj.services.none()
        if obj.can_edit_services(user):
            qs = obj.services.archived()

        qs = qs.filter(is_model=False)
        return StructureServicesSerializer(
            qs.select_related("structure", "model").prefetch_related(
                "categories",
            ),
            many=True,
        ).data

    def get_num_models(self, structure):
        return structure.get_num_visible_models(self.context["request"].user)

    def get_models(self, structure):
        class StructureModelsSerializer(ServiceListSerializer):
            structure = serializers.SlugRelatedField(
                queryset=Structure.objects.all(),
                slug_field="slug",
                required=False,
            )

            can_user_edit = serializers.SerializerMethodField()

            num_services = serializers.IntegerField()

            class Meta:
                model = ServiceModel
                fields = [
                    "categories_display",
                    "can_user_edit",
                    "department",
                    "modification_date",
                    "name",
                    "num_services",
                    "short_desc",
                    "slug",
                    "structure",
                ]

            def get_can_user_edit(self, obj):
                return obj.can_user_edit

        user = self.context.get("request").user
        target_structures = [structure]

        can_edit_current = structure.can_edit_services(user)
        can_edit_parent = False

        if structure.parent:
            target_structures.append(structure.parent)
            can_edit_parent = structure.parent.can_edit_services(user)

        qs = (
            ServiceModel.objects.filter(structure__in=target_structures)
            .annotate(
                can_user_edit=Case(
                    When(structure=structure, then=Value(can_edit_current)),
                    default=Value(can_edit_parent),
                    output_field=BooleanField(),
                ),
                num_services=Count(
                    "copies",
                    filter=~Q(copies__status=ServiceStatus.ARCHIVED),
                ),
            )
            .select_related("structure")
            .prefetch_related("categories")
        )

        return StructureModelsSerializer(
            qs,
            many=True,
        ).data

    def get_branches(self, obj):
        class StructureListSerializerWithCount(StructureListSerializer):
            num_services = serializers.IntegerField()

            class Meta:
                model = Structure
                fields = [
                    "city",
                    "department",
                    "modification_date",
                    "name",
                    "num_services",
                    "postal_code",
                    "slug",
                    "typology_display",
                ]
                lookup_field = "slug"

        user = self.context.get("request").user
        if user.is_authenticated and user.is_staff:
            branches = obj.branches.annotate(
                num_services=Count(
                    "services",
                    filter=Q(
                        services__status__in=(
                            ServiceStatus.DRAFT,
                            ServiceStatus.SUGGESTION,
                            ServiceStatus.PUBLISHED,
                        )
                    ),
                )
            )
        else:
            branches_member_of = (
                obj.branches.filter(membership__user=user)
                if user.is_authenticated
                else Structure.objects.none()
            )
            branches_other = obj.branches.exclude(pk__in=branches_member_of)
            branches = [
                *list(
                    branches_member_of.annotate(
                        num_services=Count(
                            "services",
                            filter=Q(
                                services__status__in=(
                                    ServiceStatus.DRAFT,
                                    ServiceStatus.SUGGESTION,
                                    ServiceStatus.PUBLISHED,
                                )
                            ),
                        )
                    )
                ),
                *list(
                    branches_other.annotate(
                        num_services=Count(
                            "services",
                            filter=Q(
                                services__in=Service.objects.publicly_exposed().values(
                                    "pk"
                                )
                            ),
                        )
                    )
                ),
            ]
        return StructureListSerializerWithCount(branches, many=True).data

    def get_source(self, obj):
        return (
            {"value": obj.source.value, "label": obj.source.label}
            if obj.source
            else None
        )

    def get_short_admin_names(self, obj):
        user = self.context.get("request").user
        # réservé aux personnes qui ont besoin de relancer ou de connaître les administrateurs
        if obj.can_view_members(user) or obj.is_pending_member(user):
            admins = StructureMember.objects.filter(
                structure=obj, is_admin=True, user__is_valid=True, user__is_active=True
            )
            return [a.user.get_safe_name() for a in admins]
        return []


class StructureListSerializer(StructureSerializer):
    can_edit_informations = serializers.SerializerMethodField()
    services_to_update = serializers.SerializerMethodField()

    class Meta:
        model = Structure
        fields = [
            "department",
            "modification_date",
            "name",
            "no_dora_form",
            "parent",
            "siret",
            "slug",
            "typology_display",
            "can_edit_informations",
            "services_to_update",
        ]
        lookup_field = "slug"

    def get_can_edit_informations(self, obj: Structure):
        user = self.context.get("user")
        request = self.context.get("request")
        return obj.can_edit_informations(user or request.user)

    def get_services_to_update(self, obj):
        services = getattr(obj, "prefetched_services_to_update", None)
        if services is None:
            services = obj.services.update_advised()
        return [{"name": service.name, "slug": service.slug} for service in services]


class UserSerializer(serializers.ModelSerializer):
    # We want to suppress the unique constraint validation here
    # as we might get passed an existing user email on creation
    email = serializers.EmailField(label="Email address", max_length=255, validators=[])
    full_name = serializers.CharField(source="get_full_name", read_only=True)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "full_name", "email"]


class StructureMemberSerializer(serializers.ModelSerializer):
    user = UserSerializer()

    class Meta:
        model = StructureMember
        fields = [
            "id",
            "is_admin",
            "user",
        ]
        validators = []

    def update(self, instance, validated_data):
        # For now, we don't want the user to be editable this way
        # user_data = validated_data.pop("user") if "user" in validated_data else {}
        # user = instance.user
        # for attr, value in user_data.items():
        #     setattr(user, attr, value)
        # user.save()

        if "user" in validated_data:
            validated_data.pop("user")
        with transaction.atomic():
            if instance.is_admin and validated_data.get("is_admin") is False:
                request_user = self.context["request"].user
                # le staff et les gestionnaires peuvent retirer ce rôle au dernier
                # administrateur, comme ils peuvent le retirer de la structure
                if not (
                    request_user.is_staff or instance.structure.is_manager(request_user)
                ):
                    # verrou sur la structure : évite que deux rétrogradations
                    # simultanées comptent chacune l'autre administrateur
                    Structure.objects.select_for_update().get(pk=instance.structure_id)
                    # Only remove admin status if there's at least another one
                    # (actif et validé, comme pour quitter la structure)
                    if not instance.structure.has_other_active_admin(instance):
                        raise exceptions.PermissionDenied(
                            "Il s’agit du dernier administrateur de cette "
                            "structure\u202f: désignez-en un autre avant de lui "
                            "retirer ce rôle."
                        )
            for attr, value in validated_data.items():
                if attr == "is_admin" and value is True:
                    instance.structure.admin_already_invited = True
                    instance.structure.save(update_fields=["admin_already_invited"])
                setattr(instance, attr, value)
            instance.save()
        return instance


class StructurePutativeMemberSerializer(serializers.ModelSerializer):
    user = UserSerializer()

    class Meta:
        model = StructurePutativeMember
        fields = [
            "id",
            "invited_by_admin",
            "is_admin",
            "user",
        ]
        validators = []

    def validate(self, data):
        structure_slug = self.context["request"].query_params.get("structure")
        if structure_slug:
            try:
                structure = Structure.objects.get(slug=structure_slug)
            except Structure.DoesNotExist:
                raise exceptions.NotFound
            data["structure"] = structure
        return data

    def create(self, validated_data):
        request_user = self.context["request"].user
        user_data = validated_data.pop("user")
        try:
            user = User.objects.get_by_email(user_data["email"])
        except User.DoesNotExist:
            user = User.objects.create_user(**user_data)
            user.set_unusable_password()
            user.save()
        if StructurePutativeMember.objects.filter(
            user=user, structure=validated_data["structure"]
        ).exists():
            # déjà invité
            raise exceptions.PermissionDenied
        if StructureMember.objects.filter(
            user=user, structure=validated_data["structure"]
        ).exists():
            raise exceptions.PermissionDenied
        member = StructurePutativeMember.objects.create(
            user=user,
            **validated_data,
            invited_by_admin=True,
        )
        # Si c'est un admin qui est invité, mettre à jour admin_already_invited
        if validated_data.get("is_admin", False):
            structure = validated_data["structure"]
            structure.admin_already_invited = True
            structure.save(update_fields=["admin_already_invited"])
        # Send invitation email
        send_invitation_email(
            member,
            request_user.get_full_name(),
        )
        return member
