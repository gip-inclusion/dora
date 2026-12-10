from django.conf import settings
from django.db import models
from django.utils import timezone

from dora.services.models import Service


class AnomalyQuerySet(models.QuerySet):
    def pending(self):
        """Anomalies ni signalées à la structure, ni résolues."""
        return self.filter(reported_at__isnull=True, resolution__isnull=True)


class Anomaly(models.Model):
    """Un problème relevé par un contrôle sur un service.

    Table générique, partagée par tous les contrôles : `check_name` désigne
    le contrôle, `key` ce sur quoi porte l'anomalie au sein du service.
    """

    class Resolution(models.TextChoices):
        REMOVAL_CONFIRMED = "removal_confirmed", "Retrait confirmé"
        KEPT = "kept", "Conservé"
        DISMISSED = "dismissed", "Écartée par l’équipe"

    # `check` est le nom d'une méthode de classe des modèles Django
    # (vérifications système) : le champ ne peut pas porter ce nom.
    check_name = models.CharField(verbose_name="Contrôle", max_length=100)
    service = models.ForeignKey(
        Service,
        verbose_name="Service",
        on_delete=models.CASCADE,
        related_name="audit_anomalies",
    )
    key = models.CharField(verbose_name="Clé", max_length=255)
    details = models.JSONField(verbose_name="Détails", default=dict, blank=True)

    detected_at = models.DateTimeField(
        verbose_name="Première détection", default=timezone.now
    )
    # Égale à `detected_at` à la création, voir `save()`.
    last_seen_at = models.DateTimeField(verbose_name="Dernière détection", blank=True)

    reported_at = models.DateTimeField(
        verbose_name="Signalée le", null=True, blank=True, db_index=True
    )
    # Identifiants des utilisateurs à qui l'anomalie a été signalée, jamais leurs
    # adresses : elles restent dans la table des utilisateurs et disparaissent
    # avec le compte.
    recipients = models.JSONField(
        verbose_name="Destinataires", default=list, blank=True
    )

    viewed_at = models.DateTimeField(verbose_name="Consultée le", null=True, blank=True)
    viewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Consultée par",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    resolution = models.CharField(
        verbose_name="Résolution",
        max_length=20,
        choices=Resolution.choices,
        null=True,
        blank=True,
        db_index=True,
    )
    resolved_at = models.DateTimeField(verbose_name="Résolue le", null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Résolue par",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    objects = AnomalyQuerySet.as_manager()

    class Meta:
        verbose_name = "Anomalie"
        constraints = [
            models.UniqueConstraint(
                fields=["check_name", "service", "key"],
                name="%(app_label)s_%(class)s_unique_check_service_key",
            )
        ]

    def __str__(self):
        return f"{self.check_name} / {self.service_id} / {self.key}"

    def save(self, *args, **kwargs):
        if self.last_seen_at is None:
            self.last_seen_at = self.detected_at
        return super().save(*args, **kwargs)

    @property
    def is_pending(self):
        return self.reported_at is None and self.resolution is None


class ThematiquesExtraction(models.Model):
    """Résultat de l'extraction des thématiques d'un texte, par modèle et par prompt.

    Propre au contrôle `thematiques`. Le texte du service n'est pas copié ici :
    seule son empreinte l'est.
    """

    text_hash = models.CharField(verbose_name="Empreinte du texte", max_length=64)
    model = models.CharField(verbose_name="Modèle", max_length=100)
    prompt_hash = models.CharField(verbose_name="Empreinte du prompt", max_length=64)

    # `None` quand l'extraction a échoué.
    informative = models.BooleanField(
        verbose_name="Texte informatif", null=True, blank=True
    )
    # Catégorie → `clear` ou `plausible` ; une catégorie notée `none` est absente.
    ratings = models.JSONField(verbose_name="Notes", default=dict, blank=True)
    # Liste de citations : catégorie, citation, position, citation retrouvée ou non.
    quotes = models.JSONField(verbose_name="Citations", default=list, blank=True)
    error = models.TextField(verbose_name="Erreur", blank=True)
    created_at = models.DateTimeField(verbose_name="Créée le", default=timezone.now)

    class Meta:
        verbose_name = "Extraction de thématiques"
        verbose_name_plural = "Extractions de thématiques"
        constraints = [
            models.UniqueConstraint(
                fields=["text_hash", "model", "prompt_hash"],
                name="%(app_label)s_%(class)s_unique_text_model_prompt",
            )
        ]

    def __str__(self):
        return f"{self.model} / {self.text_hash[:12]}"
