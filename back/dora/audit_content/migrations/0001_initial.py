# Écrite à la main : `makemigrations` n'a pas pu être lancé (GDAL absent du poste).
# À vérifier avec `python manage.py makemigrations --check --dry-run`.

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("services", "0027_recompute_mobilisation_link"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ThematiquesExtraction",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "text_hash",
                    models.CharField(max_length=64, verbose_name="Empreinte du texte"),
                ),
                ("model", models.CharField(max_length=100, verbose_name="Modèle")),
                (
                    "prompt_hash",
                    models.CharField(max_length=64, verbose_name="Empreinte du prompt"),
                ),
                (
                    "informative",
                    models.BooleanField(
                        blank=True, null=True, verbose_name="Texte informatif"
                    ),
                ),
                (
                    "ratings",
                    models.JSONField(blank=True, default=dict, verbose_name="Notes"),
                ),
                (
                    "quotes",
                    models.JSONField(
                        blank=True, default=list, verbose_name="Citations"
                    ),
                ),
                ("error", models.TextField(blank=True, verbose_name="Erreur")),
                (
                    "created_at",
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name="Créée le"
                    ),
                ),
            ],
            options={
                "verbose_name": "Extraction de thématiques",
                "verbose_name_plural": "Extractions de thématiques",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("text_hash", "model", "prompt_hash"),
                        name="audit_content_thematiquesextraction_unique_text_model_prompt",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="Anomaly",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "check_name",
                    models.CharField(max_length=100, verbose_name="Contrôle"),
                ),
                ("key", models.CharField(max_length=255, verbose_name="Clé")),
                (
                    "details",
                    models.JSONField(blank=True, default=dict, verbose_name="Détails"),
                ),
                (
                    "detected_at",
                    models.DateTimeField(
                        default=django.utils.timezone.now,
                        verbose_name="Première détection",
                    ),
                ),
                (
                    "last_seen_at",
                    models.DateTimeField(blank=True, verbose_name="Dernière détection"),
                ),
                (
                    "reported_at",
                    models.DateTimeField(
                        blank=True, db_index=True, null=True, verbose_name="Signalée le"
                    ),
                ),
                (
                    "recipients",
                    models.JSONField(
                        blank=True, default=list, verbose_name="Destinataires"
                    ),
                ),
                (
                    "viewed_at",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="Consultée le"
                    ),
                ),
                (
                    "resolution",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("removal_confirmed", "Retrait confirmé"),
                            ("kept", "Conservé"),
                            ("dismissed", "Écartée par l’équipe"),
                        ],
                        db_index=True,
                        max_length=20,
                        null=True,
                        verbose_name="Résolution",
                    ),
                ),
                (
                    "resolved_at",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="Résolue le"
                    ),
                ),
                (
                    "resolved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Résolue par",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="audit_anomalies",
                        to="services.service",
                        verbose_name="Service",
                    ),
                ),
                (
                    "viewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Consultée par",
                    ),
                ),
            ],
            options={
                "verbose_name": "Anomalie",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("check_name", "service", "key"),
                        name="audit_content_anomaly_unique_check_service_key",
                    )
                ],
            },
        ),
    ]
