"""Contrôle `thematiques` : thématiques portées par un service que sa description
ne justifie pas.

Un modèle lit le nom et la description de chaque service, jamais ses thématiques,
et note chaque catégorie. Une catégorie portée par le service et notée `none`
est une anomalie.

Tous les textes reçus sont extraits. Les services issus d'un modèle et ceux qui
ne portent qu'une thématique sont écartés ensuite, au moment de relever les
anomalies : aucune n'est créée pour eux.
"""

import time
from collections import Counter
from collections.abc import Callable
from typing import Any

from dora.audit_content.checks.base import AnomalyDescription, CheckResult
from dora.services.models import ServiceCategory, ServiceSubCategory

from .comparison import SetAside, compare, set_aside, text_hash
from .extraction import (
    Text,
    default_client,
    extract_missing,
    missing_texts,
    stored_extractions,
)
from .prompt import load_prompt

# Le modèle est enregistré sur chaque extraction : en changer ici fait extraire
# à nouveau tous les textes au prochain audit.
MODEL = "claude-haiku-5-5"


def _category_of(subcategory: str) -> str:
    return subcategory.split("--")[0]


class ThematiquesCheck:
    name = "thematiques"
    email_subject = "Améliorez la visibilité de vos services sur DORA et la plateforme de l’inclusion"
    email_template = "audit_content/thematiques-email.mjml"

    def __init__(
        self,
        *,
        client_factory: Callable[[], Any] = default_client,
        sleep: Callable[[float], None] = time.sleep,
    ):
        # Le client est injecté, et construit seulement s'il y a des textes à
        # extraire : les tests en passent un faux.
        self._client_factory = client_factory
        self._sleep = sleep

    def run(self, services, *, wet_run):
        services = list(services)
        model = MODEL
        prompt = load_prompt()

        hashes = {
            service.pk: text_hash(name=service.name, description=service.description)
            for service in services
        }
        texts = {
            hashes[service.pk]: Text(service.name, service.description)
            for service in services
        }
        summary = [f"modèle : {model}", f"textes distincts : {len(texts)}"]

        if wet_run:
            outcome = extract_missing(
                texts,
                model=model,
                prompt=prompt,
                client_factory=self._client_factory,
                sleep=self._sleep,
            )
        else:
            missing = missing_texts(texts, model=model, prompt_hash=prompt.hash)

        extractions = stored_extractions(texts, model=model, prompt_hash=prompt.hash)
        rated = set(prompt.slugs)
        result = CheckResult()
        for service in services:
            anomalies = compare(
                service=service,
                extraction=extractions.get(hashes[service.pk]),
                rated=rated,
            )
            if anomalies is None:
                # extraction absente ou en échec : le service n'est pas évalué
                continue
            result.assessed.append(service)
            result.anomalies.extend(anomalies)

        # Les textes de ces services sont extraits comme les autres ; c'est
        # seulement ici, au moment de relever les anomalies, qu'ils sont écartés.
        aside = Counter(set_aside(service) for service in services)
        summary += [
            f"{reason.label}, sans anomalie : {aside[reason]}" for reason in SetAside
        ]

        if wet_run:
            uninformative = sum(
                1
                for extraction in extractions.values()
                if not extraction.error and extraction.informative is False
            )
            summary += [
                f"textes extraits : {outcome.extracted}",
                f"extractions réutilisées : {len(texts) - outcome.submitted}",
                f"extractions en échec : {outcome.failed}",
                f"textes non informatifs : {uninformative}",
                f"jetons : {outcome.input_tokens} en entrée, "
                f"{outcome.output_tokens} en sortie",
            ]
        else:
            summary += [
                f"extractions déjà enregistrées : {len(texts) - len(missing)}",
                f"textes à extraire : {len(missing)}",
                "anomalies d'après les extractions enregistrées : "
                f"{len(result.anomalies)}",
            ]

        result.summary = summary
        return result

    def email_context(self, anomalies):
        by_service: dict = {}
        for anomaly in anomalies:
            by_service.setdefault(anomaly.service, []).append(anomaly)

        category_labels = self._category_labels()
        subcategory_labels = dict(
            ServiceSubCategory.objects.values_list("value", "label")
        )
        services = [
            {
                "service": service,
                "anomalies": [
                    {
                        "anomaly": anomaly,
                        "category": category_labels.get(anomaly.key, anomaly.key),
                        "subcategories": [
                            subcategory_labels.get(value, value)
                            for value in self._carried_subcategories(anomaly)
                        ],
                    }
                    for anomaly in sorted(service_anomalies, key=lambda f: f.key)
                ],
            }
            for service, service_anomalies in sorted(
                by_service.items(), key=lambda item: (item[0].name, str(item[0].pk))
            )
        ]
        return {"services": services}

    def describe(self, anomaly):
        return AnomalyDescription(
            label=self._category_labels().get(anomaly.key, anomaly.key),
            categories=[anomaly.key],
            subcategories=self._carried_subcategories(anomaly),
        )

    @staticmethod
    def _category_labels() -> dict[str, str]:
        """Libellés des thématiques tels que DORA les affiche."""
        return dict(ServiceCategory.objects.values_list("value", "label"))

    @staticmethod
    def _carried_subcategories(anomaly) -> list[str]:
        """Besoins que le service porte aujourd'hui dans la thématique de l'anomalie."""
        return sorted(
            subcategory.value
            for subcategory in anomaly.service.subcategories.all()
            if _category_of(subcategory.value) == anomaly.key
        )
