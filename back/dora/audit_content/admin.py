import json

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from dora.services.models import ServiceCategory
from dora.structures.models import Structure
from dora.users.models import User

from .checks.thematiques.comparison import carried_categories
from .checks.thematiques.extraction import NO_SUPPORT
from .models import Anomaly, ThematiquesExtraction

# Où le modèle a pris une citation ; `None` : elle n'a pas été retrouvée.
QUOTE_ORIGINS = {
    "description": "dans la description",
    "name": "dans le nom",
}


def quotes_by_category(extraction) -> dict[str, list[dict]]:
    quotes: dict[str, list[dict]] = {}
    for quote in extraction.quotes:
        quotes.setdefault(quote["category"], []).append(quote)
    return quotes


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class StateFilter(admin.SimpleListFilter):
    title = "état"
    parameter_name = "state"

    def lookups(self, request, model_admin):
        return [("pending", "En attente"), ("reported", "Signalée")]

    def queryset(self, request, queryset):
        if self.value() == "pending":
            return queryset.pending()
        if self.value() == "reported":
            return queryset.filter(reported_at__isnull=False)
        return queryset


class ViewedFilter(admin.SimpleListFilter):
    title = "consultation"
    parameter_name = "viewed"

    def lookups(self, request, model_admin):
        return [("yes", "Consultée"), ("no", "Non consultée")]

    def queryset(self, request, queryset):
        if self.value() in ("yes", "no"):
            return queryset.filter(viewed_at__isnull=self.value() == "no")
        return queryset


class StructureFilter(admin.SimpleListFilter):
    """Filtre sur une structure, posé en cliquant sur son nom dans la liste.

    Les structures sont trop nombreuses pour être toutes proposées : le filtre
    n'apparaît que lorsqu'il est actif.
    """

    title = "structure"
    parameter_name = "structure"

    def _structure(self):
        try:
            return Structure.objects.filter(pk=self.value()).first()
        except (ValueError, ValidationError):
            return None

    def lookups(self, request, model_admin):
        if not self.value():
            return []
        structure = self._structure()
        return [(self.value(), structure.name if structure else "Structure inconnue")]

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        structure = self._structure()
        if structure is None:
            return queryset.none()
        return queryset.filter(service__structure=structure)


@admin.register(Anomaly)
class AnomalyAdmin(ReadOnlyAdmin):
    list_display = [
        "check_name",
        "structure_link",
        "service",
        "key",
        "detected_at",
        "reported_at",
        "viewed_at",
        "viewed_by",
        "resolution",
        "resolved_by",
        "review_link",
    ]
    list_filter = [
        "check_name",
        StateFilter,
        ViewedFilter,
        "resolution",
        StructureFilter,
    ]
    list_select_related = ["service__structure", "viewed_by", "resolved_by"]
    search_fields = ["service__name", "service__structure__name"]
    ordering = ["-detected_at", "id"]
    date_hierarchy = "detected_at"
    actions = ["dismiss"]

    fields = [
        "check_name",
        "structure_link",
        "service_link",
        "review_link",
        "service_name",
        "service_description",
        "key",
        "evidence",
        "pretty_details",
        "detected_at",
        "last_seen_at",
        "reported_at",
        "recipient_emails",
        "viewed_at",
        "viewed_by",
        "resolution",
        "resolved_at",
        "resolved_by",
    ]
    readonly_fields = fields

    @admin.display(description="Structure", ordering="service__structure__name")
    def structure_link(self, anomaly):
        # Le lien pose le filtre sur la structure, voir `StructureFilter`.
        structure = anomaly.service.structure
        return format_html(
            '<a href="{}?structure={}">{}</a>',
            reverse("admin:audit_content_anomaly_changelist"),
            structure.pk,
            structure.name,
        )

    @admin.display(description="Fiche du service")
    def service_link(self, anomaly):
        return format_html(
            '<a href="{}">{}</a>',
            anomaly.service.get_admin_url(),
            anomaly.service.slug,
        )

    @admin.display(description="Page de revue")
    def review_link(self, anomaly):
        """La page de revue telle que la structure la voit, sans réponse
        présélectionnée. L'ouvrir en tant que membre de l'équipe n'est pas
        enregistré comme une consultation."""
        return format_html(
            '<a href="{}/audit-content/{}" target="_blank" rel="noopener">Voir</a>',
            settings.FRONTEND_URL,
            anomaly.pk,
        )

    @admin.display(description="Nom du service")
    def service_name(self, anomaly):
        return anomaly.service.name

    @admin.display(description="Description du service")
    def service_description(self, anomaly):
        return anomaly.service.description

    @admin.display(description="Détails")
    def pretty_details(self, anomaly):
        return format_html(
            "<pre>{}</pre>",
            json.dumps(anomaly.details, indent=2, ensure_ascii=False),
        )

    @admin.display(description="Destinataires")
    def recipient_emails(self, anomaly):
        """Adresses actuelles des destinataires : l'anomalie ne garde que leurs
        identifiants, un compte supprimé depuis n'a donc plus d'adresse ici."""
        if not anomaly.recipients:
            return "-"
        emails = list(
            User.objects.filter(pk__in=anomaly.recipients)
            .order_by("email")
            .values_list("email", flat=True)
        )
        deleted = len(anomaly.recipients) - len(emails)
        if deleted:
            plural = "s" if deleted > 1 else ""
            emails.append(f"{deleted} compte{plural} supprimé{plural} depuis")
        return ", ".join(emails)

    @admin.display(description="Notes du modèle")
    def evidence(self, anomaly):
        """Ce qui justifie une anomalie du contrôle `thematiques` : la note que le
        modèle a donnée à chaque thématique portée par le service, et ses citations.

        Les autres thématiques retenues par le modèle sont sur la page de l'extraction.
        """
        extraction = ThematiquesExtraction.objects.filter(
            pk=anomaly.details.get("extraction_id")
        ).first()
        if extraction is None:
            return "aucune extraction liée"

        labels = dict(ServiceCategory.objects.values_list("value", "label"))
        quotes = quotes_by_category(extraction)
        return format_html(
            '<p><a href="{}">Extraction n° {}</a></p><dl>{}</dl>',
            reverse(
                "admin:audit_content_thematiquesextraction_change",
                args=[extraction.pk],
            ),
            extraction.pk,
            format_html_join(
                "",
                "<dt><strong>{}</strong> — {}{}</dt>{}",
                (
                    (
                        labels.get(category, category),
                        extraction.ratings.get(category, NO_SUPPORT),
                        " (thématique en question)" if category == anomaly.key else "",
                        ThematiquesExtractionAdmin.quotes_html(
                            quotes.get(category, [])
                        ),
                    )
                    for category in sorted(carried_categories(anomaly.service))
                ),
            ),
        )

    @admin.action(description="Écarter les anomalies sélectionnées")
    def dismiss(self, request, queryset):
        """Écarte pour de bon une détection erronée : elle ne sera ni signalée ni recréée.

        Une anomalie déjà signalée peut être écartée tant que la structure n'y a
        pas répondu : sa page de revue indique alors qu'elle a été clôturée.
        """
        dismissed = (
            Anomaly.objects.filter(resolution__isnull=True)
            .filter(pk__in=queryset.values("pk"))
            .update(
                resolution=Anomaly.Resolution.DISMISSED,
                resolved_at=timezone.now(),
                resolved_by=request.user,
            )
        )
        self.message_user(
            request,
            f"Anomalies écartées : {dismissed}. Les anomalies déjà résolues ne sont pas modifiées.",
            messages.SUCCESS,
        )


class FailedFilter(admin.SimpleListFilter):
    title = "erreur"
    parameter_name = "failed"

    def lookups(self, request, model_admin):
        return [("yes", "En erreur"), ("no", "Sans erreur")]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.exclude(error="")
        if self.value() == "no":
            return queryset.filter(error="")
        return queryset


@admin.register(ThematiquesExtraction)
class ThematiquesExtractionAdmin(ReadOnlyAdmin):
    list_display = [
        "text_hash",
        "model",
        "prompt_hash",
        "informative",
        "has_error",
        "created_at",
    ]
    list_filter = ["model", "informative", FailedFilter]
    search_fields = ["text_hash"]
    ordering = ["-created_at", "id"]

    fields = [
        "text_hash",
        "model",
        "prompt_hash",
        "informative",
        "ratings_and_quotes",
        "error",
        "created_at",
    ]
    readonly_fields = fields

    @admin.display(description="Notes et citations")
    def ratings_and_quotes(self, extraction):
        """Les catégories retenues par le modèle, chacune avec sa note et les
        citations qui l'appuient, à la place des deux champs JSON bruts."""
        if not extraction.ratings:
            return "aucune catégorie retenue"

        quotes = quotes_by_category(extraction)

        # `clear` avant `plausible`, puis par ordre alphabétique : l'ordre des
        # clés d'un champ JSON n'est pas conservé par la base.
        categories = sorted(
            extraction.ratings.items(),
            key=lambda item: (item[1] != "clear", item[0]),
        )
        return format_html(
            "<dl>{}</dl>",
            format_html_join(
                "",
                "<dt><strong>{}</strong> — {}</dt>{}",
                (
                    (category, rating, self.quotes_html(quotes.get(category, [])))
                    for category, rating in categories
                ),
            ),
        )

    @staticmethod
    def quotes_html(quotes):
        """Les citations qui appuient une note, une par ligne."""
        if not quotes:
            return format_html("<dd><em>{}</em></dd>", "aucune citation")
        return format_html_join(
            "",
            "<dd>« {} » <small>({})</small></dd>",
            (
                (
                    quote["text"],
                    QUOTE_ORIGINS.get(quote["field"], "introuvable dans le texte")
                    if quote["found"]
                    else "introuvable dans le texte",
                )
                for quote in quotes
            ),
        )

    @admin.display(description="Erreur", boolean=True)
    def has_error(self, extraction):
        return bool(extraction.error)
