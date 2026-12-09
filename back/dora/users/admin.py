from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from rest_framework.authtoken.admin import TokenAdmin
from rest_framework.authtoken.models import TokenProxy

from dora.services.models import Bookmark, SavedSearch
from dora.structures.models import StructureMember, StructurePutativeMember

from .models import ConsentRecord, User


class StructureMemberInline(admin.TabularInline):
    model = StructureMember
    readonly_fields = ["structure"]
    extra = 0

    def has_add_permission(self, request, obj):
        return False


class StructurePutativeMemberInline(admin.TabularInline):
    model = StructurePutativeMember
    readonly_fields = ["structure"]
    extra = 0

    def has_add_permission(self, request, obj):
        return False


class SavedSearchInline(admin.TabularInline):
    model = SavedSearch
    fields = ["city_code", "city_label", "category", "creation_date"]
    readonly_fields = ["city_code", "city_label", "category", "creation_date"]
    extra = 0
    ordering = ["-creation_date"]

    def has_add_permission(self, request, obj):
        return False


class BookmarkInline(admin.TabularInline):
    model = Bookmark
    readonly_fields = ["service", "creation_date"]
    extra = 0
    ordering = ["-creation_date"]

    def has_add_permission(self, request, obj):
        return False


class UserCreationForm(forms.ModelForm):
    """A form for creating new users. Includes all the required
    fields, plus a repeated password."""

    password1 = forms.CharField(label="Password", widget=forms.PasswordInput)
    password2 = forms.CharField(
        label="Password confirmation", widget=forms.PasswordInput
    )

    class Meta:
        model = User
        fields = ("email",)

    def clean_password2(self):
        # Check that the two password entries match
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise ValidationError("Passwords don't match")
        return password2

    def save(self, commit=True):
        # Save the provided password in hashed format
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class UserAdmin(BaseUserAdmin):
    def get_actions(self, request):
        actions = super().get_actions(request)
        if "delete_selected" in actions:
            del actions["delete_selected"]
        return actions

    @admin.display(description="Versions des CGU acceptées")
    def get_cgu_versions_accepted_display(self, obj):
        if not obj.cgu_versions_accepted:
            return "Aucune version des CGU acceptée"

        rows = []
        sorted_versions = sorted(
            obj.cgu_versions_accepted.items(), key=lambda x: x[0], reverse=True
        )

        for version, date_str in sorted_versions:
            try:
                date_obj = timezone.datetime.fromisoformat(date_str)
                local_date = timezone.localtime(date_obj)
                formatted_date = local_date.strftime("%d/%m/%Y à %H:%M:%S %Z")
            except (ValueError, AttributeError):
                formatted_date = date_str

            try:
                formatted_version = timezone.datetime.strptime(
                    version, "%Y%m%d"
                ).strftime("%d/%m/%Y")
            except (ValueError, AttributeError):
                formatted_version = version

            row = format_html(
                "<tr>"
                '<td style="padding: 8px; font-weight: bold;">{}</td>'
                '<td style="padding: 8px;">{}</td>'
                "</tr>",
                formatted_version,
                formatted_date,
            )
            rows.append(row)

        rows_html = mark_safe("".join(str(row) for row in rows))

        html = format_html(
            '<table style="border-collapse: collapse; width: 100%; max-width: 500px;">'
            "<thead>"
            '<tr style="background-color: var(--darkened-bg);">'
            '<th style="padding: 8px; text-align: left; border-bottom: 2px solid var(--border-color);">Version</th>'
            '<th style="padding: 8px; text-align: left; border-bottom: 2px solid var(--border-color);">Date d\'acceptation</th>'
            "</tr>"
            "</thead>"
            "<tbody>"
            "{}"
            "</tbody>"
            "</table>",
            rows_html,
        )

        return html

    # The forms to add and change user instances
    form = UserChangeForm
    add_form = UserCreationForm

    # The fields to be used in displaying the User model.
    # These override the definitions on the base UserAdmin
    # that reference specific fields on auth.User.
    list_display = (
        "email",
        "get_full_name",
        "is_staff",
        "is_manager",
        "is_active",
        "is_valid",
        "date_joined",
        "main_activity",
    )
    list_filter = (
        "is_staff",
        "is_manager",
        "is_active",
        "is_valid",
        "departments",
        "main_activity",
    )
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "email",
                    "password",
                    "last_name",
                    "first_name",
                    "main_activity",
                    "discovery_method",
                    "discovery_method_other",
                    "get_cgu_versions_accepted_display",
                )
            },
        ),
        (
            "Permissions",
            {
                "fields": (
                    "is_staff",
                    "is_manager",
                    "departments",
                    "is_active",
                    "is_valid",
                    "sub_pc",
                )
            },
        ),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    # add_fieldsets is not a standard ModelAdmin attribute. UserAdmin
    # overrides get_fieldsets to use this attribute when creating a user.
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "password1", "password2"),
            },
        ),
    )
    search_fields = ("email", "last_name", "first_name")
    readonly_fields = [
        "discovery_method",
        "discovery_method_other",
        "get_cgu_versions_accepted_display",
    ]
    ordering = ("-date_joined",)
    filter_horizontal = ()
    inlines = [
        StructureMemberInline,
        StructurePutativeMemberInline,
        SavedSearchInline,
        BookmarkInline,
    ]


class ConsentRecordAdmin(admin.ModelAdmin):
    list_display = [
        "get_user_identifier",
        "consent_version",
        "get_consents_display",
        "created_at",
    ]

    list_filter = [
        "consent_version",
        "created_at",
    ]

    search_fields = [
        "user__email",
        "anonymous_user_hash",
        "id",
    ]

    ordering = ["-created_at"]

    readonly_fields = [
        "id",
        "user",
        "anonymous_user_hash",
        "consent_version",
        "get_consents_formatted",
        "created_at",
    ]

    fieldsets = (
        ("Identification", {"fields": ("id", "user", "anonymous_user_hash")}),
        ("Consentement", {"fields": ("consent_version", "get_consents_formatted")}),
        ("Métadonnées", {"fields": ("created_at",)}),
    )

    list_select_related = ["user"]

    # Méthode pour afficher l'identifiant utilisateur
    @admin.display(description="Identifiant", ordering="user__email")
    def get_user_identifier(self, obj):
        if obj.user:
            return obj.user.email
        return (
            f"Anonyme ({obj.anonymous_user_hash[:8]}...)"
            if obj.anonymous_user_hash
            else "N/A"
        )

    # Méthode pour afficher les consentements dans la liste (compact)
    @admin.display(description="Consentements")
    def get_consents_display(self, obj):
        if not obj.consent_choices:
            return "Aucun"

        # Créer une liste des services acceptés
        accepted = [
            key.replace("_", " ").title()
            for key, value in obj.consent_choices.items()
            if value is True
        ]

        if not accepted:
            return "❌ Tous refusés"

        return "✓ " + ", ".join(accepted)

    @admin.display(description="Consentements par service")
    def get_consents_formatted(self, obj):
        if not obj.consent_choices:
            return "Aucun consentement enregistré"

        rows = []
        for service, consented in obj.consent_choices.items():
            icon = "✓" if consented else "✗"
            color = "var(--primary)" if consented else "var(--error-fg)"
            service_name = service.replace("_", " ").title()
            status_text = "Accepté" if consented else "Refusé"

            row = format_html(
                "<tr>"
                '<td style="padding: 8px; font-weight: bold;">{}</td>'
                '<td style="padding: 8px; color: {}; font-size: 16px;">{}</td>'
                '<td style="padding: 8px;">{}</td>'
                "</tr>",
                service_name,
                color,
                icon,
                status_text,
            )
            rows.append(row)

        rows_html = mark_safe("".join(str(row) for row in rows))

        html = format_html(
            '<table style="border-collapse: collapse; width: 100%; max-width: 500px;">'
            "<thead>"
            '<tr style="background-color: var(--darkened-bg);">'
            '<th style="padding: 8px; text-align: left; border-bottom: 2px solid var(--border-color);">Service</th>'
            '<th style="padding: 8px; text-align: center; border-bottom: 2px solid var(--border-color);">Statut</th>'
            '<th style="padding: 8px; text-align: left; border-bottom: 2px solid var(--border-color);">Décision</th>'
            "</tr>"
            "</thead>"
            "<tbody>"
            "{}"
            "</tbody>"
            "</table>",
            rows_html,
        )

        return html

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class TokenProxyAdmin(TokenAdmin):
    # DRF utilise par défaut user__username, ce qui casse avec un modèle
    # User custom qui utilise l'email comme identifiant sans champ username.
    search_fields = ("key", "user__email")
    list_select_related = ("user",)
    raw_id_fields = ("user",)

    def get_readonly_fields(self, request, obj=None):
        # En édition : tous les champs du formulaire sont en lecture seule.
        # En création : l'utilisateur peut être sélectionné.
        return self.fields if obj is not None else ()


# Now register the new UserAdmin...
admin.site.register(User, UserAdmin)
admin.site.register(ConsentRecord, ConsentRecordAdmin)
admin.site.unregister(TokenProxy)
admin.site.register(TokenProxy, TokenProxyAdmin)
# ... and, since we're not using Django's built-in permissions,
# unregister the Group model from admin.
admin.site.unregister(Group)
