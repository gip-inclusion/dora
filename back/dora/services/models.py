import logging
import uuid
from datetime import datetime, timedelta

from data_inclusion.schema.v1 import ModeAccueil, ReseauPorteur, TypeService
from data_inclusion.schema.v1.modes_mobilisation import (
    ModeMobilisation,
    PersonneMobilisatrice,
)
from data_inclusion.schema.v1.publics import Public as DiPublic
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib.gis.db import models
from django.contrib.postgres.fields import ArrayField
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import CharField, Q, URLField
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.functional import cached_property
from django.utils.text import slugify

from dora.core.constants import WGS84
from dora.core.models import EnumModel, LogItem
from dora.core.utils import address_to_one_line, clean_and_shorten_description
from dora.core.validators import validate_opening_hours_str
from dora.decoupage_administratif.models import (
    EPCI,
    AdminDivisionType,
    City,
    Department,
    Region,
)
from dora.decoupage_administratif.utils import (
    get_clean_city_name,
)
from dora.structures.models import Structure

from .enums import DORA_FORM, ServiceStatus

logger = logging.getLogger(__name__)


def make_unique_slug(instance, parent_slug, value, length=20):
    base_slug = parent_slug + "-" + slugify(value)[:length]
    unique_slug = base_slug
    while Service.objects.filter(
        slug=unique_slug
    ).exists() or ServiceModel.objects.filter(slug=unique_slug):
        unique_slug = (
            base_slug + "-" + get_random_string(4, "abcdefghijklmnopqrstuvwxyz")
        )
    return unique_slug


def validate_unique_form_names(value):
    """Interdit deux documents portant le même nom dans `Service.forms`.

    Les valeurs stockées sont des clés S3 préfixées par l'environnement et la structure.
    Les documents envoyés depuis l'ajout du segment aléatoire ont la forme
    `prod/<uuid>/<aléa>/dossier.pdf` ; les plus anciens, et les services qui en ont copié
    la clé depuis un modèle, gardent `prod/<uuid>/dossier.pdf`. Seul le dernier segment
    compte ici : c'est le nom de fichier, seul affiché à l'utilisateur, qui doit rester
    distinct.
    """
    names = [form.rsplit("/", 1)[-1] for form in value]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValidationError(
            "Deux documents ne peuvent pas porter le même nom : "
            + ", ".join(duplicates)
        )


def validate_corresponding_di_publics(value):
    valid_values = {p.value for p in DiPublic}
    if value not in valid_values:
        raise ValidationError(f"Invalid profile family: {value}")


class CustomizableChoice(models.Model):
    name = models.CharField(max_length=140)
    structure = models.ForeignKey(
        Structure,
        on_delete=models.PROTECT,
        db_index=True,
        null=True,
        blank=True,
    )

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(
                fields=["name", "structure"],
                name="%(app_label)s_unique_%(class)s_by_structure",
            )
        ]

    def _get_cache_key(self, fct_name):
        return f"{self.__class__.__name__}-{fct_name}-{self.pk}"

    def __str__(self):
        cachekey = self._get_cache_key("__str__")
        cached_value = cache.get(cachekey)
        if not cached_value:
            cached_value = f"{self.name} ({'global' if not self.structure else self.structure.name})"
            cache.set(cachekey, cached_value)
        return cached_value

    def save(self, *args, **kwargs):
        cache.delete(self._get_cache_key("__str__"))
        return super().save(*args, **kwargs)


class AccessCondition(CustomizableChoice):
    class Meta(CustomizableChoice.Meta):
        verbose_name = "Critère d’admission"
        verbose_name_plural = "Critères d’admission"


class ServiceFee(EnumModel):
    class Meta:
        verbose_name = "Frais à charge"


class SavedSearchFrequency(models.TextChoices):
    NEVER = "NEVER", "Jamais"
    TWO_WEEKS = "TWO_WEEKS", "Tous les 15 jours"
    MONTHLY = "MONTHLY", "Mensuel"


class Requirement(CustomizableChoice):
    class Meta(CustomizableChoice.Meta):
        verbose_name = "Pré-requis ou compétence"
        verbose_name_plural = "Pré-requis ou compétences"


class Credential(CustomizableChoice):
    class Meta(CustomizableChoice.Meta):
        verbose_name = "Justificatif à fournir"
        verbose_name_plural = "Justificatifs à fournir"


class ExcludeObsoleteManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(is_obsolete=False)


class ServiceCategory(EnumModel):
    objects = ExcludeObsoleteManager()

    is_obsolete = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Catégorie principale"
        verbose_name_plural = "Catégories principales"


class ServiceSubCategory(EnumModel):
    objects = ExcludeObsoleteManager()

    is_obsolete = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Sous-catégorie"


class FundingLabel(EnumModel):
    class Meta:
        verbose_name = "Label de financement"
        verbose_name_plural = "Labels de financement"


class BeneficiaryAccessMode(EnumModel):
    class Meta:
        verbose_name = "Mode d'orientation bénéficiaire"
        verbose_name_plural = "Modes d'orientation bénéficiaire"


class CoachOrientationMode(EnumModel):
    class Meta:
        verbose_name = "Mode d'orientation accompagnateur"
        verbose_name_plural = "Modes d'orientation accompagnateur"


class LocationKind(EnumModel):
    class Meta:
        verbose_name = "Lieu de déroulement"
        verbose_name_plural = "Lieux de déroulement"


class ServiceSource(EnumModel):
    class Meta:
        verbose_name = "Source"


class UpdateFrequency(models.TextChoices):
    EVERY_MONTH = (
        "tous-les-mois",
        "Très souvent, je veux recevoir une alerte tous les mois",
    )
    EVERY_3_MONTHS = (
        "tous-les-3-mois",
        "Régulièrement, je veux recevoir une alerte tous les 3 mois",
    )
    EVERY_6_MONTHS = (
        "tous-les-6-mois",
        "Occasionnellement, je veux recevoir une alerte tous les 6 mois",
    )
    EVERY_12_MONTHS = (
        "tous-les-12-mois",
        "Très rarement, je veux recevoir une alerte tous les 12 mois",
    )
    EVERY_16_MONTHS = (
        "tous-les-16-mois",
        "Presque jamais, je veux recevoir une alerte tous les 16 mois",
    )
    NEVER = "jamais", "Jamais, les informations n’évoluent jamais"


class ServiceManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(is_model=False)

    def published(self):
        return self.filter(status=ServiceStatus.PUBLISHED)

    def update_advised(self):
        return self.filter(
            Q(status=ServiceStatus.PUBLISHED)
            & (
                Q(
                    update_frequency=UpdateFrequency.EVERY_MONTH,
                    modification_date__lte=timezone.now() - relativedelta(months=1),
                )
                | Q(
                    update_frequency=UpdateFrequency.EVERY_3_MONTHS,
                    modification_date__lte=timezone.now() - relativedelta(months=3),
                )
                | Q(
                    update_frequency=UpdateFrequency.EVERY_6_MONTHS,
                    modification_date__lte=timezone.now() - relativedelta(months=6),
                )
                | Q(
                    update_frequency=UpdateFrequency.EVERY_12_MONTHS,
                    modification_date__lte=timezone.now() - relativedelta(months=12),
                )
                | Q(
                    update_frequency=UpdateFrequency.EVERY_16_MONTHS,
                    modification_date__lte=timezone.now() - relativedelta(months=16),
                )
            )
        )

    def draft(self):
        return self.filter(status=ServiceStatus.DRAFT)

    def active(self):
        return self.exclude(status=ServiceStatus.ARCHIVED)

    def archived(self):
        return self.filter(status=ServiceStatus.ARCHIVED)

    def update_mandatory(self):
        return self.published().filter(
            modification_date__lte=timezone.now()
            - timedelta(days=settings.NUM_DAYS_BEFORE_MANDATORY_SERVICE_UPDATE),
        )

    def expired_drafts(self):
        return self.draft().filter(
            creation_date__lte=timezone.now()
            - timedelta(days=settings.NUM_DAYS_BEFORE_DRAFT_SERVICE_NOTIFICATION),
        )

    def publicly_exposed(self):
        return (
            self.published()
            .exclude(structure__is_obsolete=True)
            .exclude(structure__in=Structure.objects.orphans())
            .exclude(suspension_date__lt=timezone.localdate())
        )


def get_diffusion_zone_details_display(
    diffusion_zone_type: AdminDivisionType,
    diffusion_zone_details: str,
) -> str:
    if diffusion_zone_type == AdminDivisionType.COUNTRY:
        return "France entière"

    if diffusion_zone_type == AdminDivisionType.CITY:
        city = City.objects.get_from_code(diffusion_zone_details)
        # TODO: we'll probably want to log and correct a missing code
        return f"{city.name} ({city.department})" if city else ""

    item = None

    if diffusion_zone_type == AdminDivisionType.EPCI:
        item = EPCI.objects.get_from_code(diffusion_zone_details)
    elif diffusion_zone_type == AdminDivisionType.DEPARTMENT:
        item = Department.objects.get_from_code(diffusion_zone_details)
    elif diffusion_zone_type == AdminDivisionType.REGION:
        item = Region.objects.get_from_code(diffusion_zone_details)
    # TODO: we'll probably want to log and correct a missing code
    return item.name if item else ""


def get_update_needed(
    status: ServiceStatus,
    update_frequency: UpdateFrequency,
    modification_date: datetime,
) -> bool:
    if status != ServiceStatus.PUBLISHED:
        return False

    if update_frequency == UpdateFrequency.EVERY_MONTH:
        needed_threshold = relativedelta(months=1)
    elif update_frequency == UpdateFrequency.EVERY_3_MONTHS:
        needed_threshold = relativedelta(months=3)
    elif update_frequency == UpdateFrequency.EVERY_6_MONTHS:
        needed_threshold = relativedelta(months=6)
    elif update_frequency == UpdateFrequency.EVERY_12_MONTHS:
        needed_threshold = relativedelta(months=12)
    elif update_frequency == UpdateFrequency.EVERY_16_MONTHS:
        needed_threshold = relativedelta(months=16)
    else:
        return False

    threshold_date = modification_date + needed_threshold

    return timezone.now() >= threshold_date


class Service(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=100, blank=True, null=True, unique=True)

    ##############
    # Presentation
    name = models.CharField(verbose_name="Nom de l’offre", max_length=150)
    # Ne pas utiliser short_desc et utiliser la propriété `short_description`
    short_desc = models.TextField(verbose_name="Résumé", max_length=280, blank=True)
    full_desc = models.TextField(
        verbose_name="Descriptif complet de l’offre", blank=True
    )
    # Dérivée du couple ci-dessus par `save()`, jamais saisie.
    description = models.TextField(
        verbose_name="Description", max_length=10000, blank=True
    )

    ##########
    # Typology

    # `null` (et non chaîne vide) pour les services sans type : l'absence de type est une
    # information à part entière, à ne pas confondre avec une valeur non renseignée.
    kind = models.CharField(
        verbose_name="Type de service",
        max_length=255,
        choices=[(t.value, t.label) for t in TypeService],
        null=True,
        blank=True,
        default=None,
    )

    categories = models.ManyToManyField(
        ServiceCategory,
        verbose_name="Catégories principales",
        blank=True,
    )

    subcategories = models.ManyToManyField(
        ServiceSubCategory,
        verbose_name="Sous-catégorie",
        blank=True,
    )

    funding_labels = models.ManyToManyField(
        FundingLabel,
        verbose_name="Labels de financement",
        blank=True,
    )

    ############
    # Conditions

    conditions_acces = models.TextField(
        verbose_name="Conditions d'accès", blank=True, null=True, default=None
    )
    publics_derived_from_conditions = ArrayField(
        models.CharField(
            max_length=255, validators=[validate_corresponding_di_publics]
        ),
        default=list,
        blank=True,
        verbose_name="Publics dérivés des conditions d'accès",
    )
    access_conditions = models.ManyToManyField(
        AccessCondition, verbose_name="Critères d’admission", blank=True
    )
    publics = ArrayField(
        models.CharField(
            max_length=255, validators=[validate_corresponding_di_publics]
        ),
        default=list,
        blank=True,
        verbose_name="Publics (référentiel DI)",
    )
    publics_precisions = models.TextField(
        blank=True, default="", verbose_name="Précisions publics"
    )
    is_cumulative = models.BooleanField(verbose_name="Solution cumulable", default=True)

    fee_condition = models.ForeignKey(
        ServiceFee,
        verbose_name="Frais à charge",
        on_delete=models.PROTECT,
        blank=True,
        null=True,
    )
    fee_details = models.TextField(verbose_name="Détail des frais", blank=True)

    ############
    # Modalities

    beneficiaries_access_modes = models.ManyToManyField(
        BeneficiaryAccessMode,
        verbose_name="Comment mobiliser la solution en tant que bénéficiaire",
        blank=True,
    )

    beneficiaries_access_modes_external_form_link = URLField(
        verbose_name="Lien vers le formulaire externe", blank=True
    )

    beneficiaries_access_modes_external_form_link_text = CharField(
        verbose_name="L’intitulé du lien vers le formulaire externe",
        max_length=27,
        blank=True,
    )

    beneficiaries_access_modes_other = CharField(
        verbose_name="Autre", max_length=280, blank=True
    )

    coach_orientation_modes = models.ManyToManyField(
        CoachOrientationMode,
        verbose_name="Comment orienter un bénéficiaire en tant qu’accompagnateur",
        blank=True,
    )

    coach_orientation_modes_external_form_link = URLField(
        verbose_name="Lien vers le formulaire externe", blank=True
    )

    coach_orientation_modes_external_form_link_text = CharField(
        verbose_name="L’intitulé du lien vers le formulaire externe",
        max_length=27,
        blank=True,
    )

    coach_orientation_modes_other = CharField(
        verbose_name="Autre", max_length=280, blank=True
    )

    mobilisation_modes = ArrayField(
        models.CharField(
            max_length=255,
            choices=[(m.value, m.label) for m in ModeMobilisation],
        ),
        verbose_name="Modes de mobilisation",
        blank=True,
        null=True,
        default=None,
    )
    mobilisable_by = ArrayField(
        models.CharField(
            max_length=255,
            choices=[(p.value, p.label) for p in PersonneMobilisatrice],
        ),
        verbose_name="Mobilisable par",
        blank=True,
        null=True,
        default=None,
    )
    mobilisation_details = models.TextField(
        verbose_name="Précisions sur la mobilisation",
        blank=True,
        null=True,
        default=None,
    )
    mobilisation_link = URLField(
        verbose_name="Lien de mobilisation",
        blank=True,
        null=True,
        default=None,
    )
    zone_eligibilite = ArrayField(
        models.CharField(max_length=255),
        verbose_name="Zone d’éligibilité",
        blank=True,
        null=True,
        default=list,
    )

    requirements = models.ManyToManyField(
        Requirement,
        verbose_name="Quels sont les pré-requis ou compétences ?",
        blank=True,
    )
    credentials = models.ManyToManyField(
        Credential, verbose_name="Quels sont les justificatifs à fournir ?", blank=True
    )

    forms = ArrayField(
        models.CharField(max_length=1024),
        verbose_name="Partagez les documents à compléter",
        blank=True,
        default=list,
        validators=[validate_unique_form_names],
    )
    online_form = models.URLField(
        verbose_name="Formulaire en ligne à compléter",
        blank=True,
    )

    ########################
    # Practical informations

    # Contact

    contact_name = models.CharField(
        max_length=140, verbose_name="Nom du contact référent", blank=True
    )
    contact_phone = models.CharField(
        verbose_name="Numéro de téléphone", max_length=10, blank=True
    )
    contact_email = models.EmailField(verbose_name="Courriel", blank=True)
    is_contact_info_public = models.BooleanField(
        verbose_name="Rendre mes informations publiques",
        default=False,
    )

    # Location

    location_kinds = models.ManyToManyField(
        LocationKind,
        verbose_name="Lieu de déroulement",
        blank=True,
    )

    remote_url = models.URLField(verbose_name="Lien visioconférence", blank=True)
    address1 = models.CharField(verbose_name="Adresse", max_length=255, blank=True)
    address2 = models.CharField(
        verbose_name="Compléments d’adresse", max_length=255, blank=True
    )
    postal_code = models.CharField(verbose_name="Code postal", max_length=5, blank=True)
    city_code = models.CharField(verbose_name="Code INSEE", max_length=5, blank=True)
    # lecture seule
    city = models.CharField(verbose_name="Ville", max_length=255, blank=True)
    #
    geom = models.PointField(
        srid=WGS84, geography=True, spatial_index=True, null=True, blank=True
    )

    diffusion_zone_type = models.CharField(
        max_length=10,
        choices=AdminDivisionType.choices,
        verbose_name="Zone de diffusion",
        db_index=True,
        blank=True,
    )
    diffusion_zone_details = models.CharField(max_length=9, db_index=True, blank=True)
    qpv_or_zrr = models.BooleanField(default=False)

    recurrence = models.CharField(verbose_name="Récurrence", max_length=140, blank=True)
    horaires_accueil = models.CharField(
        verbose_name="Horaires d'accueil du public",
        max_length=255,
        blank=True,
        null=True,
        validators=[validate_opening_hours_str],
    )

    suspension_date = models.DateField(
        verbose_name="Jusqu’au", null=True, blank=True, db_index=True
    )

    appointment_link = models.URLField(
        verbose_name="Lien de prise de rendez-vous", blank=True
    )

    ##########
    # Duration

    duration_weekly_hours = models.PositiveIntegerField(
        verbose_name="Nombre d'heures par semaine",
        help_text="Nombre d'heures par semaine pour effectuer ce service. (par défaut, 1)",
        blank=True,
        null=True,
    )

    duration_weeks = models.PositiveIntegerField(
        verbose_name="Nombre de semaines",
        help_text="Nombre de semaines que durent le service (par défaut, 1)",
        blank=True,
        null=True,
    )

    ##########
    # Metadata

    structure = models.ForeignKey(
        Structure,
        verbose_name="Structure",
        on_delete=models.PROTECT,
        db_index=True,
        related_name="services",
    )

    status = models.CharField(
        max_length=20,
        choices=ServiceStatus.choices,
        verbose_name="Statut",
        db_index=True,
        null=True,
        blank=True,
    )

    creation_date = models.DateTimeField(auto_now_add=True)
    modification_date = models.DateTimeField(blank=True, null=True)
    publication_date = models.DateTimeField(blank=True, null=True)

    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, blank=True, null=True
    )
    last_editor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="+",
        blank=True,
        null=True,
    )

    is_model = models.BooleanField(default=False)

    model = models.ForeignKey(
        "ServiceModel",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="copies",
    )
    sync_checksum = models.CharField(max_length=32, blank=True)
    last_sync_checksum = models.CharField(max_length=32, blank=True)

    source = models.ForeignKey(
        ServiceSource, null=True, blank=True, on_delete=models.PROTECT
    )
    data_inclusion_id = models.TextField(blank=True, db_index=True)
    data_inclusion_source = models.TextField(blank=True, db_index=True)

    update_frequency = models.CharField(
        max_length=16,
        choices=UpdateFrequency.choices,
        default=UpdateFrequency.EVERY_6_MONTHS,
        verbose_name="Fréquence de mise à jour",
        db_index=True,
        blank=False,
        null=False,
    )

    objects = ServiceManager()
    # Inclut les modèles de services, exclus par `objects`
    including_models = models.Manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="%(app_label)s_%(class)s_status_not_empty_except_models",
                condition=Q(is_model=False) | Q(status__isnull=True),
            )
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return self.get_frontend_url()

    def get_previous_status(self):
        try:
            item = ServiceStatusHistoryItem.objects.filter(service=self).latest()
            if item.new_status != self.status:
                logging.error(
                    "Inconsistent status history",
                    extra={
                        "service": self.slug,
                        "current_status": self.status,
                        "reported_current_status": item.new_status,
                        "history_item": item.id,
                    },
                )
            return item.previous_status
        except ServiceStatusHistoryItem.DoesNotExist:
            return None

    def save(self, user=None, *args, **kwargs):
        if not self.slug:
            self.slug = make_unique_slug(self, self.structure.slug, self.name)
        self.city = get_clean_city_name(self.city_code)
        return super().save(*args, **kwargs)

    def can_read(self, user):
        return Service.objects.publicly_exposed().filter(pk=self.pk).exists() or (
            user.is_authenticated
            and (
                user.is_staff
                or self.structure.is_manager(user)
                or self.structure.is_member(user)
            )
        )

    def can_write(self, user):
        return user.is_authenticated and (
            user.is_staff
            or self.structure.is_manager(user)
            or self.structure.is_member(user)
        )

    def get_frontend_url(self):
        return f"{settings.FRONTEND_URL}/services/{self.slug}"

    def get_dora_form_url(self):
        return f"{self.get_frontend_url()}/orienter"

    def get_emplois_form_url(self):
        return f"{settings.EMPLOIS_FRONTEND_URL}/insertion/orientations/dora--{self.id}/start"

    def is_dora_form_activated(self):
        coach_orientation_mode_values = set(
            m.value for m in self.coach_orientation_modes.all()
        )

        return DORA_FORM in coach_orientation_mode_values

    def get_admin_url(self):
        admin_path = reverse("admin:services_service_change", args=[self.id])
        return f"{settings.BACKEND_URL}{admin_path}"

    def log_note(self, user, msg):
        LogItem.objects.create(service=self, user=user, message=msg.strip())

    def get_diffusion_zone_details_display(self):
        return get_diffusion_zone_details_display(
            self.diffusion_zone_type,
            self.diffusion_zone_details,
        )

    def get_update_needed(self):
        return get_update_needed(
            status=self.status,
            update_frequency=self.update_frequency,
            modification_date=self.modification_date,
        )

    def is_orientable(self):
        structure_blacklisted = False
        if siret := self.structure.siret:
            structure_blacklisted = siret[0:9] in settings.ORIENTATION_SIRENE_BLACKLIST
        return bool(
            self.status == ServiceStatus.PUBLISHED
            and (
                self.is_orientable_ft_service()
                or (
                    not self.structure.disable_orientation_form
                    and not structure_blacklisted
                    and self.contact_email
                )
            )
        )

    @property
    def contact_info_filled(self):
        # L'e-mail et le téléphone peuvent être obfusqués
        # en mode anonyme / non-connecté (voir AnonymousServiceSerializer).
        return bool(self.contact_email or self.contact_phone)

    @cached_property
    def short_description(self):
        # Résumé dérivé de la description, pour les usages hors mise en forme.
        # Remplace l'ancienne colonne `short_desc`, qui n'est plus saisie.
        return clean_and_shorten_description(self.description)

    def address_line(self):
        return address_to_one_line(
            self.address1, self.address2, self.postal_code, self.city
        )

    def is_orientable_ft_service(self) -> bool:
        # indique si le service est inclus dans la "white-list" des services FT orientables
        # voir FranceTravailOrientableService
        return self.orientable_ft_services.exists()

    def get_missing_properties_for_publishing(self) -> list[str]:
        missing = []

        if not self.contact_name:
            missing.append("nom du contact")

        if not self.contact_phone:
            missing.append("phone du contact")

        if not self.diffusion_zone_type:
            missing.append("périmètre d'intervention")

        if self.location_kinds.count() == 0:
            missing.append("lieu de déroulement")

        if self.location_kinds.filter(value=ModeAccueil.EN_PRESENTIEL).exists():
            if not self.city:
                missing.append("ville")

            if not self.postal_code:
                missing.append("code postale")

            if not self.address1:
                missing.append("adresse")

        return missing

    def is_eligible_for_publishing(self) -> bool:
        return len(self.get_missing_properties_for_publishing()) == 0


class ServiceModelManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(is_model=True)


class ServiceModel(Service):
    objects = ServiceModelManager()

    class Meta:
        verbose_name = "Modèle"
        proxy = True


class ServiceStatusHistoryItem(models.Model):
    service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="status_history_item"
    )
    date = models.DateTimeField(auto_now=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )

    new_status = models.CharField(
        max_length=20,
        choices=ServiceStatus.choices,
        verbose_name="Nouveau statut",
        db_index=True,
    )

    previous_status = models.CharField(
        max_length=20,
        choices=ServiceStatus.choices,
        verbose_name="Statut précédent",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-date"]
        verbose_name = "Historique des statuts de service"
        get_latest_by = "date"

    def __str__(self):
        return f"{self.service_id} {self.previous_status} => {self.new_status}"


class ServiceModificationHistoryItem(models.Model):
    service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="history_item"
    )
    date = models.DateTimeField(auto_now=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    fields = ArrayField(
        models.CharField(
            max_length=50,
        ),
    )
    status = models.CharField(
        max_length=20,
        choices=ServiceStatus.choices,
        verbose_name="Statut après modification",
        default="",
        blank=True,
        db_index=True,
    )

    class Meta:
        ordering = ["-date"]
        verbose_name = "Historique de modification de service"


class Bookmark(models.Model):
    user = models.ForeignKey("users.User", on_delete=models.CASCADE)
    service = models.ForeignKey("Service", on_delete=models.CASCADE, null=True)
    di_id = models.TextField(blank=True)
    creation_date = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "service"],
                condition=Q(service__isnull=False),
                name="%(app_label)s_unique_service_bookmark",
            ),
            models.UniqueConstraint(
                fields=["user", "di_id"],
                condition=~Q(di_id=""),
                name="%(app_label)s_unique_di_bookmark",
            ),
        ]


class SavedSearch(models.Model):
    user = models.ForeignKey("users.User", on_delete=models.CASCADE)
    creation_date = models.DateTimeField(auto_now_add=True, db_index=True)
    city_code = models.CharField(verbose_name="Code INSEE de la recherche")
    city_label = models.CharField(verbose_name="Label de la ville")
    category = models.ForeignKey(
        ServiceCategory,
        verbose_name="Thématique",
        blank=True,
        null=True,
        on_delete=models.CASCADE,
    )
    subcategories = models.ManyToManyField(
        ServiceSubCategory,
        verbose_name="Besoins",
        blank=True,
    )
    kinds = ArrayField(
        models.CharField(
            max_length=255,
            choices=[(t.value, t.label) for t in TypeService],
        ),
        verbose_name="Types de service",
        blank=True,
        default=list,
    )
    fees = models.ManyToManyField(ServiceFee, verbose_name="Frais à charge", blank=True)
    location_kinds = models.ManyToManyField(
        LocationKind,
        verbose_name="Lieu de déroulement",
        blank=True,
    )
    funding_labels = models.ManyToManyField(
        FundingLabel,
        verbose_name="Labels de financement",
        blank=True,
    )
    frequency = models.CharField(
        max_length=10,
        choices=SavedSearchFrequency.choices,
        default=SavedSearchFrequency.TWO_WEEKS,
        verbose_name="Fréquence",
    )
    last_notification_date = models.DateField(default=datetime.now)

    class Meta:
        verbose_name = "Recherche sauvegardé"
        verbose_name_plural = "Recherches sauvegardées"

    def get_recent_services(self, cutoff_date):
        from dora import data_inclusion

        di_client = data_inclusion.di_client_factory()

        category = None
        if self.category:
            category = self.category

        subcategories = None
        if self.subcategories.exists():
            subcategories = self.subcategories.values_list("value", flat=True)

        kinds = self.kinds or None

        fees = None
        if self.fees.exists():
            fees = self.fees.values_list("value", flat=True)

        location_kinds = None
        if self.location_kinds.exists():
            location_kinds = self.location_kinds.values_list("value", flat=True)

        # Récupération des résultats de la recherche
        from .search import search_services

        results, metadata = search_services(
            None,
            di_client,
            self.city_code,
            [category.value] if category and not subcategories else None,
            subcategories,
            kinds,
            fees,
            location_kinds,
        )

        # On garde les contenus qui ont été publiés depuis la dernière notification
        return [
            r
            for r in results
            if r["publication_date"] is not None
            and datetime.fromisoformat(r["publication_date"]).date() > cutoff_date
        ]


class FranceTravailOrientableService(models.Model):
    """
    Certaines agences FT vont pouvoir rendre orientables certains de leurs services,
    contenus dans une "white list" qui sera gérée par l'équipe DORA.
    C'est une fonctionnalité (encore) marginale et dédiée à FT :
    il est préférable d'externaliser cette donnée plutôt que de la reporter sur le modèle `Service`.
    """

    created_at = models.DateTimeField(
        auto_now_add=True, verbose_name="date de création"
    )
    structure = models.ForeignKey(
        Structure,
        on_delete=models.PROTECT,
        related_name="orientable_ft_services_agencies",
    )
    service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="orientable_ft_services"
    )

    class Meta:
        verbose_name = "service France Travail orientable"
        verbose_name_plural = "services France Travail orientables"
        constraints = [
            models.UniqueConstraint(
                fields=["structure", "service"],
                name="unique_structure_service",
            )
        ]

    def clean(self):
        if ReseauPorteur.FRANCE_TRAVAIL.value not in (
            self.structure.reseaux_porteurs or []
        ):
            raise ValidationError(
                f"La structure {self.structure} n'est pas une agence France Travail"
            )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)
