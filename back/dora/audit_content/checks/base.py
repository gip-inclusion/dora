"""Ce qu'un contrôle de l'audit des contenus doit offrir, et ce qu'il rend.

Aucune classe de base : un contrôle est un objet qui a

- `name` : son identifiant, enregistré sur les anomalies ;
- `run(services, *, wet_run) -> CheckResult` : évalue les services. Sans
  `wet_run`, il n'appelle aucun service externe et n'écrit rien : il rend
  seulement ce qu'il sait déjà, et décrit dans son résumé ce qu'un lancement
  réel ferait ;
- `describe(anomaly) -> AnomalyDescription` : ce que la page de revue affiche
  d'une anomalie ;
- pour son e-mail, envoyé à une structure pour les anomalies qu'il y a
  relevées : `email_subject`, `email_template` (un gabarit MJML complet) et
  `email_context(anomalies) -> dict`. Le gabarit reçoit en plus `structure`,
  et chaque anomalie porte `remove_url` et `keep_url`, les liens vers sa page
  de revue (voir `audit_content/anomaly-actions.mjml`).

Un contrôle ne choisit ni les structures ni les services qu'il reçoit, et
n'écrit rien dans la table `Anomaly` : il rend ce qu'il a relevé, et le
magasin d'anomalies (`dora.audit_content.anomalies`) s'occupe du reste.
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

from dora.services.models import Service


@dataclass(frozen=True)
class DetectedAnomaly:
    """Un problème relevé sur un service, pas encore enregistré."""

    service_id: uuid.UUID
    # ce sur quoi porte l'anomalie au sein du service
    key: str
    # libre, pour l'admin et l'e-mail du contrôle
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class CheckResult:
    # Services que le contrôle a pu évaluer. Les anomalies des autres services
    # sont laissées telles quelles.
    assessed: list[Service] = field(default_factory=list)
    anomalies: list[DetectedAnomaly] = field(default_factory=list)
    # lignes propres au contrôle, pour le résumé de la commande
    summary: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AnomalyDescription:
    """Ce que la page de revue affiche d'une anomalie."""

    label: str
    # valeurs des thématiques et des besoins du service à mettre en évidence
    categories: list[str] = field(default_factory=list)
    subcategories: list[str] = field(default_factory=list)
