import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from dora.audit_content import checks
from dora.audit_content.checks.base import (
    AnomalyDescription,
    CheckResult,
    DetectedAnomaly,
)

TEST_TEMPLATES_DIR = Path(__file__).parent / "templates"


class FakeCheck:
    """Contrôle factice : tout ce qu'un contrôle doit offrir, et rien d'autre.

    Il relève les services dont le nom contient `MARKER`, et ne sait pas évaluer
    ceux dont le nom contient `UNASSESSED_MARKER`.
    """

    name = "fake"
    email_subject = "Objet factice"
    email_template = "audit_content_tests/fake-email.mjml"
    email_title = "E-mail factice"

    MARKER = "[fake]"
    UNASSESSED_MARKER = "[skip]"
    KEY = "marker"

    def __init__(self):
        # un appel à `run` par élément : services, wet_run
        self.calls = []

    def run(self, services, *, wet_run):
        services = list(services)
        self.calls.append({"services": services, "wet_run": wet_run})
        assessed = [
            service
            for service in services
            if self.UNASSESSED_MARKER not in service.name
        ]
        anomalies = [
            DetectedAnomaly(
                service_id=service.id,
                key=self.KEY,
                details={"name": service.name},
            )
            for service in assessed
            if self.MARKER in service.name
        ]
        return CheckResult(
            assessed=assessed,
            anomalies=anomalies,
            summary=[f"services évalués : {len(assessed)}"],
        )

    def email_context(self, anomalies):
        return {"title": self.email_title, "anomalies": anomalies}

    def describe(self, anomaly):
        return AnomalyDescription(
            label="Anomalie factice",
            categories=["mobilite"],
            subcategories=["mobilite--preparer-un-permis"],
        )


@pytest.fixture
def check_list(monkeypatch):
    """Remplace la liste des contrôles par une liste vide, que le test remplit."""
    replacement = []
    monkeypatch.setattr(checks, "CHECKS", replacement)
    return replacement


@pytest.fixture
def fake_templates(settings):
    """Rend trouvable le gabarit de l'e-mail du contrôle factice."""
    settings.TEMPLATES = [
        {**engine, "DIRS": [*engine["DIRS"], str(TEST_TEMPLATES_DIR)]}
        for engine in settings.TEMPLATES
    ]


@pytest.fixture
def fake_check(check_list, fake_templates):
    """Le contrôle factice, seul contrôle de la liste."""
    check = FakeCheck()
    check_list.append(check)
    return check


# Faux client Anthropic


def succeeded_result(payload, *, input_tokens=100, output_tokens=50, stop="end_turn"):
    """Résultat réussi d'une requête du lot. `payload` : la sortie du modèle,
    un dictionnaire (sérialisé en JSON) ou un texte brut."""
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(
        type="succeeded",
        message=SimpleNamespace(
            stop_reason=stop,
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(
                input_tokens=input_tokens, output_tokens=output_tokens
            ),
        ),
    )


def errored_result(detail="overloaded_error"):
    return SimpleNamespace(type="errored", error=SimpleNamespace(error=detail))


def model_output(slugs, *, informative=True, ratings=None, quotes=()):
    """Sortie du modèle : toutes les catégories notées `none`, sauf `ratings`."""
    return {
        "informative": informative,
        "ratings": {slug: "none" for slug in slugs} | (ratings or {}),
        "quotes": [{"category": category, "text": text} for category, text in quotes],
    }


class FakeAnthropic:
    """Faux client Anthropic, réduit à l'API des lots.

    Il enregistre les lots soumis et rend, pour chaque requête, ce que renvoie
    `responder(request)` : un résultat, ou `None` pour ne rien rendre.
    """

    def __init__(self, responder, *, polls=1):
        self.responder = responder
        # nombre d'appels à `retrieve` avant que le lot soit terminé
        self.polls = polls
        self.batches = []
        self.retrieve_calls = 0
        self.messages = SimpleNamespace(batches=self)

    @property
    def requests(self):
        """Toutes les requêtes soumises, tous lots confondus."""
        return [request for batch in self.batches for request in batch]

    def _batch(self, batch_id, *, ended):
        return SimpleNamespace(
            id=batch_id,
            processing_status="ended" if ended else "in_progress",
            request_counts=SimpleNamespace(processing=0, succeeded=0, errored=0),
        )

    def create(self, *, requests):
        self.batches.append(list(requests))
        return self._batch(f"batch_{len(self.batches)}", ended=self.polls == 0)

    def retrieve(self, batch_id):
        self.retrieve_calls += 1
        return self._batch(batch_id, ended=self.retrieve_calls >= self.polls)

    def results(self, batch_id):
        for request in self.batches[int(batch_id.removeprefix("batch_")) - 1]:
            result = self.responder(request)
            if result is not None:
                yield SimpleNamespace(custom_id=request["custom_id"], result=result)


@pytest.fixture(autouse=True)
def no_real_anthropic_client(monkeypatch):
    """Jamais de client réel dans les tests : `envs/secrets.env` peut contenir une
    vraie clé, que le SDK lirait dans l'environnement."""

    def refuse(*args, **kwargs):
        raise AssertionError("les tests ne construisent pas de client Anthropic réel")

    monkeypatch.setattr("anthropic.Anthropic", refuse)


@pytest.fixture
def fake_anthropic():
    """Fabrique de faux clients : `fake_anthropic(responder, polls=1)`."""
    return FakeAnthropic
