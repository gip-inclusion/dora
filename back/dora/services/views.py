from datetime import timedelta
from operator import itemgetter
from typing import Optional
from urllib.parse import unquote

import requests
from data_inclusion.schema.v1 import (
    ModeMobilisation,
    PersonneMobilisatrice,
    TypeService,
)
from data_inclusion.schema.v1.publics import Public as DiPublic
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http.response import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.timezone import now
from furl import furl
from rest_framework import (
    exceptions,
    mixins,
    permissions,
    serializers,
    status,
    viewsets,
)
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

import dora.data_inclusion as data_inclusion
from dora.core.pagination import OptionalPageNumberPagination
from dora.core.utils import TRUTHY_VALUES
from dora.data_inclusion.mappings import map_service
from dora.decoupage_administratif.models import EPCI, AdminDivisionType, City
from dora.decoupage_administratif.utils import arrdt_to_main_insee_code
from dora.services.emails import send_service_feedback_email
from dora.services.enums import ServiceStatus
from dora.services.models import (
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
    ServiceModificationHistoryItem,
    ServiceStatusHistoryItem,
    ServiceSubCategory,
    UpdateFrequency,
)
from dora.services.search import (
    MAX_DISTANCE,
    search_keyword,
    search_services,
)
from dora.services.utils import synchronize_service_from_model
from dora.stats.models import DeploymentLevel, DeploymentState
from dora.structures.models import Structure, StructureMember

from .serializers import (
    AnonymousServiceSerializer,
    BookmarkSerializer,
    FeedbackSerializer,
    SavedSearchSerializer,
    SearchKeywordQuerySerializer,
    ServiceListSerializer,
    ServiceModelSerializer,
    ServiceSerializer,
)
from .utils import update_sync_checksum

OPTIONS_CACHE_VERSION = 2


class ServicePermission(permissions.BasePermission):
    def has_permission(self, request, view):
        user = request.user

        if request.method == "DELETE":
            return user and user.is_authenticated

        # Anybody can read
        if request.method in permissions.SAFE_METHODS:
            return True

        # Authentified user can read and write
        return user and user.is_authenticated

    def has_object_permission(self, request, view, service):
        user = request.user
        # Only suggestions can be deleted
        if (
            request.method == "DELETE"
            and not service.status == ServiceStatus.SUGGESTION
        ):
            return False

        # Anybody can read
        if request.method in permissions.SAFE_METHODS:
            return True

        return service.can_write(user)


def warm_diffusion_zone_caches(services):
    # Évite le N+1 sur `City`/`EPCI` au rendu de la liste : un SELECT IN par
    # type au lieu d'une requête par service. `Department`/`Region` utilisent
    # déjà un cache "tout charger d'un coup" au premier appel.
    city_codes = set()
    epci_codes = set()
    for s in services:
        if not s.diffusion_zone_details:
            continue
        if s.diffusion_zone_type == AdminDivisionType.CITY:
            city_codes.add(s.diffusion_zone_details)
        elif s.diffusion_zone_type == AdminDivisionType.EPCI:
            epci_codes.add(s.diffusion_zone_details)
    if city_codes:
        City.objects.warm_cache(city_codes)
    if epci_codes:
        EPCI.objects.warm_cache(epci_codes)


def get_visible_services(user):
    all_services = (
        Service.objects.all()
        .select_related("structure", "model")
        .prefetch_related(
            "categories",
            "subcategories",
            "access_conditions",
            "beneficiaries_access_modes",
            "coach_orientation_modes",
            "requirements",
            "credentials",
            "location_kinds",
        )
        .filter(structure__is_obsolete=False)
    )

    # Tout le monde voit les services exposés à data·inclusion (et à l'API v2)
    exposed = Q(pk__in=Service.objects.publicly_exposed().values("pk"))

    if not user or not user.is_authenticated:
        qs = all_services.filter(exposed)
    # Staff can see everything
    elif user.is_staff:
        qs = all_services
    elif user.is_manager and user.departments:
        qs = all_services.filter(
            exposed
            | Q(structure__department__in=user.departments)
            | Q(structure__membership__user=user)
        )
    else:
        # Authentified users can see everything in their structure
        # plus exposed services for other structures
        qs = all_services.filter(exposed | Q(structure__membership__user=user))
    return qs.distinct()


class ServiceViewSet(
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [ServicePermission]
    pagination_class = OptionalPageNumberPagination

    lookup_field = "slug"

    def get_queryset(self):
        user = self.request.user
        structure_slug = self.request.query_params.get("structure")
        published_only = self.request.query_params.get("published") in TRUTHY_VALUES

        qs = get_visible_services(user)

        if structure_slug:
            qs = qs.filter(structure__slug=structure_slug)

        if published_only:
            qs = qs.filter(status=ServiceStatus.PUBLISHED)

        return qs.order_by("-modification_date")

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        if page is not None:
            warm_diffusion_zone_caches(page)
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        services = list(queryset)
        warm_diffusion_zone_caches(services)
        serializer = self.get_serializer(services, many=True)
        return Response(serializer.data)

    def get_serializer_class(self):
        if self.action == "list":
            return ServiceListSerializer
        # We only want to expose the full ServiceSerializer if the user was
        # effectively validated:
        # - either they are staff
        # - either they have a validated email, and are members of a structure
        user = self.request.user
        if user.is_authenticated and (
            user.is_staff
            or (user.is_valid and StructureMember.objects.filter(user=user).exists())
        ):
            return ServiceSerializer
        return AnonymousServiceSerializer

    @action(
        detail=True,
        methods=["post"],
        url_path="feedback",
        permission_classes=[permissions.IsAuthenticated],
    )
    def post_dora_service_feedback(self, request, slug):
        serializer = FeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data

        service = self.get_object()
        structure = service.structure
        recipients = {admin.email for admin in structure.admins}
        last_editor = service.last_editor
        # L'éditeur a pu être retiré de la structure depuis sa dernière modification
        if (
            last_editor
            and structure.active_membership.filter(user=last_editor).exists()
        ):
            recipients.add(last_editor.email)

        # Structure sans admin ni éditeur membre : le support est prévenu, et le
        # signalement va aux autres membres, sinon aux contacts du service ou de la
        # structure, qui n'ont pas forcément de compte pour modifier le service
        is_fallback = not recipients
        can_edit = True
        if is_fallback:
            recipients = set(
                structure.active_membership.values_list("user__email", flat=True)
            )
        if not recipients:
            can_edit = False
            fallback_email = service.contact_email or structure.email
            if fallback_email:
                recipients.add(fallback_email)

        send_service_feedback_email(
            service.name,
            service.get_absolute_url(),
            list(recipients),
            d["notify_support"] or is_fallback,
            d["reasons"],
            request.user.get_full_name(),
            request.user.email,
            d["details"],
            can_edit=can_edit,
        )

        return Response(status=201)

    # La désérialisation crée en base les choix personnalisés saisis en texte libre
    # (`CreatablePrimaryKeyRelatedField`) avant le contrôle des droits sur la
    # structure : une écriture refusée doit les annuler.
    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    def perform_create(self, serializer):
        pub_date = None
        if serializer.validated_data.get("status") == ServiceStatus.PUBLISHED:
            pub_date = timezone.now()

        service = serializer.save(
            creator=self.request.user,
            last_editor=self.request.user,
            publication_date=pub_date,
            modification_date=timezone.now(),
        )

        if service.status == ServiceStatus.PUBLISHED:
            service.log_note(self.request.user, "Service publié")
        if service.model:
            service.last_sync_checksum = service.model.sync_checksum
            service.save()

    def _log_history(self, serializer, new_status=""):
        changed_fields = []
        for key, value in serializer.validated_data.items():
            original_value = getattr(serializer.instance, key)
            if type(original_value).__name__ == "ManyRelatedManager":
                original_value = set(original_value.all())
                has_changed = set(value) != original_value
            else:
                has_changed = value != original_value
            if has_changed:
                changed_fields.append(key)
        if changed_fields:
            ServiceModificationHistoryItem.objects.create(
                service=serializer.instance,
                user=self.request.user,
                fields=changed_fields,
                status=new_status,
            )
        return changed_fields

    def _update_status(self, service, new_status, previous_status, user):
        if new_status == ServiceStatus.PUBLISHED:
            service.publication_date = timezone.now()
            service.save()

        ServiceStatusHistoryItem.objects.create(
            service=service,
            user=user,
            new_status=new_status,
            previous_status=previous_status,
        )

    def perform_update(self, serializer):
        mark_synced = self.request.data.get("mark_synced", "") in TRUTHY_VALUES

        status_before_update = serializer.instance.status
        status_after_update = (
            serializer.validated_data.get("status") or status_before_update
        )

        # Historique de modifications
        self._log_history(serializer, status_after_update)

        # Synchronisation avec les modèles
        last_sync_checksum = serializer.instance.last_sync_checksum
        if mark_synced and serializer.instance.model:
            last_sync_checksum = serializer.instance.model.sync_checksum

        # Enregistrement des mises à jour
        service = serializer.save(
            last_editor=self.request.user,
            last_sync_checksum=last_sync_checksum,
            modification_date=timezone.now(),
        )

        # Historique des statuts
        if status_before_update != service.status:
            self._update_status(
                service, service.status, status_before_update, self.request.user
            )

    @action(
        detail=False,
        methods=["POST"],
        url_path="update-from-model",
        permission_classes=[permissions.IsAuthenticated],
    )
    def update_services_from_model(self, request):
        service_slugs = self.request.data.get("services")

        user = self.request.user
        services = Service.objects.filter(slug__in=service_slugs)

        # Vérification des permissions
        for service in services:
            if not service.can_write(user):
                raise PermissionDenied

        for service in services:
            synchronize_service_from_model(service, service.model)

            service.last_editor = self.request.user
            service.last_sync_checksum = service.model.sync_checksum
            service.modification_date = timezone.now()
            service.save()

        return Response(status=204)

    @action(
        detail=False,
        methods=["POST"],
        url_path="reject-update-from-model",
        permission_classes=[permissions.IsAuthenticated],
    )
    def reject_update_services_from_model(self, request):
        data = self.request.data.get("data")
        user = self.request.user

        for row in data:
            model_slug = row.get("model_slug", None)
            service_slug = row.get("service_slug", None)

            if model_slug and service_slug:
                service = Service.objects.filter(slug=service_slug).first()
                model = ServiceModel.objects.filter(slug=model_slug).first()

                if model and service and service.can_write(user):
                    service.last_sync_checksum = model.sync_checksum
                    service.save()

        return Response(status=204)

    @action(
        detail=False,
        methods=["POST"],
        url_path="mark-as-up-to-date",
        permission_classes=[permissions.IsAuthenticated],
    )
    def mark_services_as_up_to_date(self, request):
        service_slugs = self.request.data.get("services")

        user = self.request.user
        services = Service.objects.filter(slug__in=service_slugs)

        # Vérification des permissions
        for service in services:
            if not service.can_write(user):
                raise PermissionDenied

        for service in services:
            service.last_editor = self.request.user
            service.modification_date = timezone.now()
            service.save()

        return Response(status=204)


class BookmarkViewSet(
    viewsets.GenericViewSet,
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = BookmarkSerializer

    def get_queryset(self):
        user = self.request.user
        visible_and_active_services = get_visible_services(user).exclude(
            status=ServiceStatus.ARCHIVED
        )
        return Bookmark.objects.filter(
            Q(service__isnull=True) | Q(service__in=visible_and_active_services),
            user=user,
        ).order_by("-creation_date")

    def create(self, request):
        slug = request.data.get("slug")
        is_di = request.data.get("is_di")
        service = None
        if slug and not is_di:
            try:
                service = Service.objects.get(slug=slug)
            except Service.DoesNotExist:
                raise NotFound
        if service and not service.can_read(request.user):
            raise PermissionDenied

        bookmark, created = Bookmark.objects.get_or_create(
            user=self.request.user,
            service=service if not is_di else None,
            di_id=slug if is_di else "",
        )
        if not created:
            raise ValidationError("ce bookmark existe déjà")

        return Response(status=status.HTTP_201_CREATED)


class SavedSearchViewSet(
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = SavedSearchSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        return SavedSearch.objects.filter(user=user).order_by("-creation_date")

    def get_serializer(self, *args, **kwargs):
        if self.action == "list":
            serializer_class = self.get_serializer_class()
            kwargs.setdefault("context", self.get_serializer_context())
            return serializer_class(with_new_services_count=True, *args, **kwargs)
        return super().get_serializer(*args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(
        detail=True,
        methods=["get"],
        url_path="recent",
        permission_classes=[permissions.AllowAny],
    )
    def get_recent_services(self, request, pk):
        saved_search = self.get_object()
        if saved_search.user != request.user:
            raise exceptions.PermissionDenied()
        results = saved_search.get_recent_services(
            (now() - timedelta(days=settings.RECENT_SERVICES_CUTOFF_DAYS)).date()
        )
        results.sort(key=itemgetter("publication_date"), reverse=True)
        return Response(results)


class ModelViewSet(ServiceViewSet):
    def get_serializer_class(self):
        return ServiceModelSerializer

    def get_queryset(self):
        structure_slug = self.request.query_params.get("structure")

        all_models = (
            ServiceModel.objects.all()
            .select_related(
                "structure",
            )
            .prefetch_related(
                "categories",
                "subcategories",
                "access_conditions",
                "beneficiaries_access_modes",
                "coach_orientation_modes",
                "requirements",
                "credentials",
                "location_kinds",
            )
        )
        # Everybody can see models

        qs = all_models
        if structure_slug:
            qs = qs.filter(structure__slug=structure_slug)

        return qs.order_by("-modification_date").distinct()

    def perform_create(self, serializer):
        user = self.request.user
        service_slug = self.request.data.get("service")
        service = None
        # Création d'un modèle à partir d'un service
        if service_slug:
            try:
                service = Service.objects.get(slug=service_slug)
            except Service.DoesNotExist:
                raise Http404

            # On peut uniquement transformer en modèle un service
            # d'une de nos structures
            if not service.structure.can_edit_services(user):
                raise PermissionDenied

            if service.model:
                raise ValidationError("Impossible de copier un service synchronisé")

        structure_slug = self.request.data.get("structure")
        try:
            structure = Structure.objects.get(slug=structure_slug)
        except Structure.DoesNotExist:
            raise Http404
        # On peut uniquement copier vers une structure dont on fait partie
        if not structure.can_edit_services(user):
            raise PermissionDenied

        model = serializer.save(
            creator=self.request.user,
            last_editor=self.request.user,
            is_model=True,
            modification_date=timezone.now(),
        )
        assert model.structure == structure

        # Doit être fait après la première sauvegarde pour prendre en compte
        # les champs M2M
        model.sync_checksum = update_sync_checksum(model)
        model.save()
        if service:
            service.model = model
            service.last_sync_checksum = model.sync_checksum
            service.save()

    def perform_update(self, serializer):
        changed_fields = self._log_history(serializer)
        model = serializer.save(
            last_editor=self.request.user,
            modification_date=timezone.now(),
        )

        model.sync_checksum = update_sync_checksum(model)
        model.save()

        if changed_fields:
            model.log_note(
                self.request.user,
                f"Modèle modifié ({' / '.join(changed_fields)})",
            )

        if self.request.data.get("update_all_services", "") in TRUTHY_VALUES:
            if changed_fields:
                note = f"Service modifié automatiquement suite à la mise à jour de son modèle ({' / '.join(changed_fields)})"
            else:
                note = "Service resynchronisé automatiquement avec son modèle"

            services = Service.objects.filter(model_id=model.id)

            for service in services:
                synchronize_service_from_model(service, model)

                service.log_note(self.request.user, note)

                ServiceModificationHistoryItem.objects.create(
                    service=service,
                    user=self.request.user,
                    fields=changed_fields,
                    status=service.status,
                )

                service.last_editor = self.request.user
                service.last_sync_checksum = model.sync_checksum
                service.modification_date = timezone.now()

                # On ne vérifie pas les droits sur les services liés au modèle,
                # en partant du principe que s'il peut modifier le modèle
                # alors il peut modifier les services liés
                service.save()


@api_view()
@permission_classes([permissions.AllowAny])
def options(request):
    class CustomChoiceSerializer(serializers.ModelSerializer):
        value = serializers.IntegerField(source="id")
        label = serializers.CharField(source="name")
        structure = serializers.SlugRelatedField(slug_field="slug", read_only=True)

        class Meta:
            fields = ["value", "label", "structure"]

    class AccessConditionSerializer(CustomChoiceSerializer):
        class Meta(CustomChoiceSerializer.Meta):
            model = AccessCondition

    class RequirementSerializer(CustomChoiceSerializer):
        class Meta(CustomChoiceSerializer.Meta):
            model = Requirement

    class CredentialSerializer(CustomChoiceSerializer):
        class Meta(CustomChoiceSerializer.Meta):
            model = Credential

    class ServiceCategorySerializer(serializers.ModelSerializer):
        class Meta:
            model = ServiceCategory
            fields = ["value", "label"]

    class ServiceSubCategorySerializer(serializers.ModelSerializer):
        class Meta:
            model = ServiceSubCategory
            fields = ["value", "label"]

    class BeneficiaryAccessModeSerializer(serializers.ModelSerializer):
        class Meta:
            model = BeneficiaryAccessMode
            fields = ["value", "label"]

    class CoachOrientationModeSerializer(serializers.ModelSerializer):
        class Meta:
            model = CoachOrientationMode
            fields = ["value", "label"]

    class LocationKindSerializer(serializers.ModelSerializer):
        class Meta:
            model = LocationKind
            fields = ["value", "label"]

    class ServiceFeeSerializer(serializers.ModelSerializer):
        class Meta:
            model = ServiceFee
            fields = ["value", "label"]

    class FundingLabelsSerializer(serializers.ModelSerializer):
        class Meta:
            model = FundingLabel
            fields = ["value", "label"]

    def filter_custom_choices(choices):
        user = request.user
        if user.is_staff:
            return choices

        filters = Q(structure_id=None)

        if user.is_authenticated:
            user_structures = StructureMember.objects.filter(user=user).values_list(
                "structure_id", flat=True
            )
            filters |= Q(structure_id__in=user_structures)

            if user.is_manager and user.departments:
                manager_structures = Structure.objects.filter(
                    department__in=user.departments
                )
                filters |= Q(structure__in=manager_structures)

        return choices.filter(filters)

    # Seule la réponse anonyme est mise en cache : pour un utilisateur connecté, les choix
    # personnalisés dépendent de ses droits, qui peuvent changer à tout moment.
    use_cache = not request.user.is_authenticated

    # Si les options sont modifiées, il faut incrémenter OPTIONS_CACHE_VERSION pour que les changements
    # soient pris en compte immédiatement
    if use_cache:
        cached_data = cache.get("options:anon", version=OPTIONS_CACHE_VERSION)
        if cached_data is not None:
            return Response(cached_data)

    result = {
        "categories": ServiceCategorySerializer(
            ServiceCategory.objects.all(), many=True
        ).data,
        "subcategories": ServiceSubCategorySerializer(
            ServiceSubCategory.objects.all(), many=True
        ).data,
        # servis depuis le référentiel DI ; la liste alimente aussi les filtres de recherche,
        # qui restent multi-valués
        "kinds": [
            {"value": t.value, "label": t.label}
            for t in sorted(TypeService, key=lambda t: t.label)
        ],
        "fee_conditions": ServiceFeeSerializer(
            ServiceFee.objects.all(), many=True
        ).data,
        "beneficiaries_access_modes": BeneficiaryAccessModeSerializer(
            BeneficiaryAccessMode.objects.all(), many=True
        ).data,
        "coach_orientation_modes": CoachOrientationModeSerializer(
            CoachOrientationMode.objects.all(), many=True
        ).data,
        "location_kinds": LocationKindSerializer(
            LocationKind.objects.all(), many=True
        ).data,
        "access_conditions": AccessConditionSerializer(
            filter_custom_choices(
                AccessCondition.objects.select_related("structure").all()
            ),
            many=True,
            context={"request": request},
        ).data,
        "publics": [
            {"value": p.value, "label": p.label}
            for p in DiPublic
            if p.value != DiPublic.TOUS_PUBLICS
        ],
        "requirements": RequirementSerializer(
            filter_custom_choices(
                Requirement.objects.select_related("structure").all()
            ),
            many=True,
            context={"request": request},
        ).data,
        "credentials": CredentialSerializer(
            filter_custom_choices(Credential.objects.select_related("structure").all()),
            many=True,
            context={"request": request},
        ).data,
        "diffusion_zone_type": [
            {"value": c[0], "label": c[1]} for c in AdminDivisionType.choices
        ],
        "update_frequencies": [
            {"value": c[0], "label": c[1]} for c in UpdateFrequency.choices
        ],
        "deployment_departments": [
            s["department_code"]
            for s in DeploymentState.objects.filter(
                state__in=[DeploymentLevel.IN_PROGRESS, DeploymentLevel.FINALIZING]
            ).values()
        ],
        "funding_labels": FundingLabelsSerializer(
            FundingLabel.objects.all(), many=True
        ).data,
        "mobilisable_by": [
            {"value": p.value, "label": p.label}
            for p in sorted(PersonneMobilisatrice, key=lambda p: p.label)
        ],
        "mobilisation_modes": [
            {"value": m.value, "label": m.label}
            for m in sorted(ModeMobilisation, key=lambda m: m.label)
        ],
    }

    if use_cache:
        cache.set("options:anon", result, timeout=3600, version=OPTIONS_CACHE_VERSION)
    return Response(result)


@api_view()
@permission_classes([permissions.AllowAny])
def service_di(request, di_id: str):
    """Retrieve a single service from data.inclusion.

    The ``di_client`` acts as an entrypoint to the data.inclusion service repository.

    The output format matches the ServiceSerializer.
    """
    di_service_id = unquote(di_id)

    user_agent = request.META.get("HTTP_USER_AGENT")
    user_hash = request.META.get("HTTP_ANONYMOUS_USER_HASH")

    di_client = data_inclusion.di_client_factory()

    try:
        raw_service = di_client.retrieve_service(
            id=di_service_id,
            user_agent=user_agent,
            user_hash=user_hash,
        )
    except requests.ConnectionError:
        return Response(status=status.HTTP_502_BAD_GATEWAY)

    if raw_service is None:
        return Response(status=status.HTTP_404_NOT_FOUND)

    return Response(map_service(raw_service, request.user.is_authenticated))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def post_di_service_feedback(request, di_id: str):
    # Vérification de la validité des données
    serializer = FeedbackSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    d = serializer.validated_data

    # Récupération et sérialisation du service DI
    di_client = data_inclusion.di_client_factory()
    try:
        raw_service = di_client.retrieve_service(id=di_id)
    except requests.ConnectionError:
        return Response(status=status.HTTP_502_BAD_GATEWAY)
    if raw_service is None:
        return Response(status=status.HTTP_404_NOT_FOUND)

    service_name = raw_service["nom"]
    service_url = furl(settings.FRONTEND_URL) / "services" / f"di--{di_id}"
    contact_email = raw_service["courriel"] or raw_service["structure"]["courriel"]

    send_service_feedback_email(
        service_name,
        service_url,
        [contact_email] if contact_email else [],
        d["notify_support"],
        d["reasons"],
        request.user.get_full_name(),
        request.user.email,
        d["details"],
        can_edit=False,
    )

    return Response(status=201)


def _validate_search_categories_and_subcategories(
    categories_list: Optional[list[str]], subcategories_list: Optional[list[str]]
) -> None:
    """Valide que les catégories et sous-catégories fournies existent et ne sont pas obsolètes.

    Raises:
        ValidationError: Si des catégories ou sous-catégories sont invalides
    """
    invalid_categories = []
    invalid_subcategories = []

    if categories_list:
        valid_categories = set(ServiceCategory.objects.values_list("value", flat=True))
        invalid_categories = [
            cat for cat in categories_list if cat not in valid_categories
        ]

    if subcategories_list:
        valid_subcategories = set(
            ServiceSubCategory.objects.values_list("value", flat=True)
        )
        invalid_subcategories = [
            subcat for subcat in subcategories_list if subcat not in valid_subcategories
        ]

    if invalid_categories or invalid_subcategories:
        error_parts = []
        if invalid_categories:
            error_parts.append(
                f"Catégories invalides : {', '.join(invalid_categories)}"
            )
        if invalid_subcategories:
            error_parts.append(
                f"Sous-catégories invalides : {', '.join(invalid_subcategories)}"
            )
        raise ValidationError(
            " ; ".join(error_parts),
            code="invalid_categories_or_subcategories",
        )


@api_view()
@permission_classes([permissions.AllowAny])
def search_services_view(request):
    city_code = request.GET.get("city")
    categories = request.GET.get("cats")
    subcategories = request.GET.get("subs")
    kinds = request.GET.get("kinds")
    fees = request.GET.get("fees")
    locs = request.GET.get("locs")
    lat = request.GET.get("lat")
    lon = request.GET.get("lon")

    categories_list = categories.split(",") if categories is not None else None
    subcategories_list = subcategories.split(",") if subcategories is not None else None
    kinds_list = kinds.split(",") if kinds is not None else None
    fees_list = fees.split(",") if fees is not None else None
    locs_list = locs.split(",") if locs is not None else None
    lat = float(lat) if lat else None
    lon = float(lon) if lon else None

    _validate_search_categories_and_subcategories(categories_list, subcategories_list)

    city_code = arrdt_to_main_insee_code(city_code)
    city = get_object_or_404(City, pk=city_code)

    di_client = data_inclusion.di_client_factory()

    sorted_services, metadata = search_services(
        request=request,
        di_client=di_client,
        city_code=city_code,
        categories=categories_list,
        subcategories=subcategories_list,
        kinds=kinds_list,
        fees=fees_list,
        location_kinds=locs_list,
        lat=lat,
        lon=lon,
    )

    # Le centre de recherche est soit les coordonnées fournies, soit le centre de la ville
    if lat and lon:
        search_center = [lon, lat]
    elif city.center:
        search_center = [city.center.x, city.center.y]
    else:
        search_center = None

    return Response(
        {
            "search_center": search_center,
            "search_radius_km": MAX_DISTANCE,
            "funding_labels": metadata["funding_labels"],
            "services": sorted_services,
        }
    )


@api_view()
@permission_classes([permissions.AllowAny])
def search_keyword_view(request):
    serializer = SearchKeywordQuerySerializer(data=request.GET)
    serializer.is_valid(raise_exception=True)

    # Les params GET ne correspondant à aucun champ du serializer sont ignorés.
    query = serializer.data
    categories = query.pop("cats")
    subcategories = query.pop("subs")
    categories = [
        # Use more specific subcategories.
        cat
        for cat in categories
        if not any(sub.startswith(cat) for sub in subcategories)
    ]
    if categories:
        subcategories.extend(
            ServiceSubCategory.objects.filter(
                Q.create(
                    [Q(value__startswith=cat) for cat in categories],
                    connector=Q.OR,
                )
            ).values_list("value", flat=True)
        )
    query["thematiques"] = subcategories

    city = None
    # La recherche par mots-clés d·i (/search) ne cherche pas aux alentours de
    # la commune (contrairement à /search/services).
    if city_code := query.pop("code_commune", None):
        city_code = arrdt_to_main_insee_code(city_code)
        try:
            city = City.objects.get(pk=city_code)
        except City.DoesNotExist:
            query["code_commune"] = city_code
        else:
            query["lon"] = city.center.x
            query["lat"] = city.center.y
    sorted_services, metadata = search_keyword(request, query)

    search_center = None
    lon = query.get("lon")
    if lon is not None:
        search_center = [lon, query["lat"]]
    if search_center is None:
        sum_x, sum_y, total = 0, 0, 0
        for service in sorted_services:
            if coords := service["coordinates"]:
                [x, y] = coords
                sum_x += x
                sum_y += y
                total += 1
        if total:
            search_center = [sum_x / total, sum_y / total]

    # Limitation du nombre de pages et de résultats pour ne pas submerger les utilisateurs
    service_pages = min(metadata["services_pages"], settings.KEYWORD_SEARCH_MAX_PAGES)
    service_total = min(
        metadata["services_total"],
        settings.KEYWORD_SEARCH_MAX_PAGES * settings.KEYWORD_SEARCH_PAGE_SIZE,
    )

    return Response(
        {
            "search_center": search_center,
            "services": sorted_services,
            "services_pages": service_pages,
            "services_total": service_total,
        }
    )
