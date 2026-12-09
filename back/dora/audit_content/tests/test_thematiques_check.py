import pytest
from django.core import mail
from django.core.management import call_command

from dora.audit_content import checks
from dora.audit_content.checks import thematiques
from dora.audit_content.checks.thematiques import ThematiquesCheck
from dora.audit_content.checks.thematiques.comparison import text_hash
from dora.audit_content.checks.thematiques.prompt import load_prompt
from dora.audit_content.emails import send_anomalies_notification
from dora.audit_content.models import Anomaly, ThematiquesExtraction
from dora.core.test_utils import make_model, make_published_service, make_structure
from dora.services.models import ServiceCategory, ServiceSubCategory

from .conftest import errored_result, model_output, succeeded_result
from .factories import make_anomaly, make_audited_structure, make_extraction

DEFAULT_MODEL = "claude-haiku-5-5"

PERMIS = "mobilite--preparer-un-permis"
EQUIPEMENT = "numerique--acquerir-un-equipement"

NAME = "Atelier mobilité"
DESCRIPTION = "Nous préparons au permis de conduire."


def never_called():
    raise AssertionError("le client ne devrait pas être construit")


def no_sleep(seconds):
    pass


def make_check(client=None):
    return ThematiquesCheck(
        client_factory=(lambda: client) if client else never_called, sleep=no_sleep
    )


def make_service(structure=None, **kwargs):
    """Un service portant mobilité et numérique, dont le texte ne parle que de mobilité."""
    return make_published_service(
        structure=structure or make_structure(),
        **{
            "name": NAME,
            "description": DESCRIPTION,
            "categories": "mobilite,numerique",
            "subcategories": f"{PERMIS},{EQUIPEMENT}",
        }
        | kwargs,
    )


def mobility_only(prompt):
    """Le modèle ne retient que la mobilité : `numerique` est noté `none`."""
    return lambda request: succeeded_result(
        model_output(
            prompt.slugs,
            ratings={"mobilite": "clear"},
            quotes=[("mobilite", "permis de conduire")],
        ),
        input_tokens=4000,
        output_tokens=2000,
    )


@pytest.fixture
def prompt():
    return load_prompt()


# À blanc


def test_dry_run_calls_no_client_and_writes_nothing(prompt):
    service = make_service()
    other = make_service(name="Autre atelier", description="Une autre description.")

    result = make_check().run([service, other], wet_run=False)

    assert not ThematiquesExtraction.objects.exists()
    assert result.assessed == []
    assert result.anomalies == []
    summary = "\n".join(result.summary)
    assert f"modèle : {DEFAULT_MODEL}" in summary
    assert "textes distincts : 2" in summary
    assert "extractions déjà enregistrées : 0" in summary
    assert "textes à extraire : 2" in summary
    # pas de montant : le nombre de textes à extraire suffit à juger d'un lancement
    assert "coût" not in summary
    assert "anomalies d'après les extractions enregistrées : 0" in summary


def test_dry_run_gives_the_anomalies_of_stored_extractions(prompt):
    service = make_service()
    other = make_service(name="Autre atelier", description="Une autre description.")
    make_extraction(
        text_hash=text_hash(name=NAME, description=DESCRIPTION),
        model=DEFAULT_MODEL,
        prompt_hash=prompt.hash,
        ratings={"mobilite": "clear"},
    )

    result = make_check().run([service, other], wet_run=False)

    assert result.assessed == [service]
    assert [(f.service_id, f.key) for f in result.anomalies] == [
        (service.id, "numerique")
    ]
    summary = "\n".join(result.summary)
    assert "extractions déjà enregistrées : 1" in summary
    assert "textes à extraire : 1" in summary
    assert "anomalies d'après les extractions enregistrées : 1" in summary
    assert ThematiquesExtraction.objects.count() == 1


# Lancement réel


def test_wet_run_extracts_stores_and_returns_anomalies(prompt, fake_anthropic):
    client = fake_anthropic(mobility_only(prompt))
    service = make_service()

    result = make_check(client).run([service], wet_run=True)

    stored = ThematiquesExtraction.objects.get()
    assert stored.model == DEFAULT_MODEL
    assert stored.ratings == {"mobilite": "clear"}
    assert result.assessed == [service]
    assert len(result.anomalies) == 1
    anomaly = result.anomalies[0]
    assert (anomaly.service_id, anomaly.key) == (service.id, "numerique")
    assert anomaly.details == {
        "extraction_id": stored.pk,
        "subcategories": [EQUIPEMENT],
    }
    summary = "\n".join(result.summary)
    assert "textes distincts : 1" in summary
    assert "textes extraits : 1" in summary
    assert "extractions réutilisées : 0" in summary
    assert "extractions en échec : 0" in summary
    assert "textes non informatifs : 0" in summary
    assert "jetons : 4000 en entrée, 2000 en sortie" in summary
    assert "coût" not in summary


def test_wet_run_extracts_a_shared_text_once(prompt, fake_anthropic):
    client = fake_anthropic(mobility_only(prompt))
    first = make_service()
    # même texte, d'autres thématiques : une seule extraction, un autre résultat
    second = make_service(categories="mobilite,sante", subcategories=PERMIS)

    result = make_check(client).run([first, second], wet_run=True)

    assert len(client.requests) == 1
    assert ThematiquesExtraction.objects.count() == 1
    assert result.assessed == [first, second]
    assert {(f.service_id, f.key) for f in result.anomalies} == {
        (first.id, "numerique"),
        (second.id, "sante"),
    }


def test_wet_run_reuses_stored_extractions(prompt, fake_anthropic):
    client = fake_anthropic(mobility_only(prompt))
    service = make_service()
    make_extraction(
        text_hash=text_hash(name=NAME, description=DESCRIPTION),
        model=DEFAULT_MODEL,
        prompt_hash=prompt.hash,
        ratings={"mobilite": "clear", "numerique": "plausible"},
    )

    result = make_check(client).run([service], wet_run=True)

    assert client.batches == []
    assert result.assessed == [service]
    assert result.anomalies == []
    summary = "\n".join(result.summary)
    assert "textes extraits : 0" in summary
    assert "extractions réutilisées : 1" in summary


def test_wet_run_counts_failed_and_uninformative_texts(prompt, fake_anthropic):
    def responder(request):
        content = request["params"]["messages"][0]["content"]
        if "Flou" in content:
            return succeeded_result(model_output(prompt.slugs, informative=False))
        return errored_result()

    vague = make_service(name="Flou", description="Voir sur place.")
    failed = make_service(name="Panne", description="Une description.")

    result = make_check(fake_anthropic(responder)).run([vague, failed], wet_run=True)

    # un texte non informatif est évalué, une extraction en échec ne l'est pas
    assert result.assessed == [vague]
    assert result.anomalies == []
    summary = "\n".join(result.summary)
    assert "extractions en échec : 1" in summary
    assert "textes non informatifs : 1" in summary


def test_services_set_aside_are_extracted_but_get_no_anomaly(prompt, fake_anthropic):
    client = fake_anthropic(mobility_only(prompt))
    structure = make_structure()
    kept = make_service(structure)
    templated = make_service(
        structure,
        name="Issu d'un modèle",
        model=make_model(structure=structure),
    )
    single = make_service(
        structure,
        name="Une thématique",
        categories="numerique",
        subcategories=EQUIPEMENT,
    )

    result = make_check(client).run([kept, templated, single], wet_run=True)

    # les trois textes sont extraits : le tri se fait après
    assert len(client.requests) == 3
    assert ThematiquesExtraction.objects.count() == 3
    assert result.assessed == [kept, templated, single]
    assert [(f.service_id, f.key) for f in result.anomalies] == [(kept.id, "numerique")]
    summary = "\n".join(result.summary)
    assert "services issus d'un modèle, sans anomalie : 1" in summary
    assert "services à une seule thématique, sans anomalie : 1" in summary


def test_dry_run_counts_the_services_set_aside(prompt):
    single = make_service(categories="numerique", subcategories=EQUIPEMENT)
    make_extraction(
        text_hash=text_hash(name=NAME, description=DESCRIPTION),
        model=DEFAULT_MODEL,
        prompt_hash=prompt.hash,
        ratings={"mobilite": "clear"},
    )

    result = make_check().run([single], wet_run=False)

    assert result.anomalies == []
    summary = "\n".join(result.summary)
    assert "services issus d'un modèle, sans anomalie : 0" in summary
    assert "services à une seule thématique, sans anomalie : 1" in summary


# Option


def test_the_model_is_fixed_by_the_check_then_used_and_stored(prompt, fake_anthropic):
    client = fake_anthropic(mobility_only(prompt))

    make_check(client).run([make_service()], wet_run=True)

    assert thematiques.MODEL == "claude-haiku-5-5"
    assert client.requests[0]["params"]["model"] == "claude-haiku-5-5"
    assert ThematiquesExtraction.objects.get().model == "claude-haiku-5-5"


# Page de revue et e-mail


def test_describe_gives_the_category_label_and_its_carried_subcategories():
    service = make_service()
    anomaly = make_anomaly(
        service=service,
        check_name="thematiques",
        key="numerique",
        details={"subcategories": [EQUIPEMENT]},
    )

    description = make_check().describe(anomaly)

    assert description.label == ServiceCategory.objects.get(value="numerique").label
    assert description.categories == ["numerique"]
    assert description.subcategories == [EQUIPEMENT]


def test_describe_follows_the_subcategories_the_service_carries_now():
    # le service a changé depuis la détection : il ne porte plus ce besoin
    service = make_service(subcategories=PERMIS)
    anomaly = make_anomaly(
        service=service,
        check_name="thematiques",
        key="numerique",
        details={"subcategories": [EQUIPEMENT]},
    )

    assert make_check().describe(anomaly).subcategories == []


def test_email_context_groups_anomalies_by_service():
    structure = make_structure()
    first = make_service(structure, name="Atelier A")
    second = make_service(structure, name="Atelier B")
    anomalies = [
        make_anomaly(service=second, check_name="thematiques", key="numerique"),
        make_anomaly(service=first, check_name="thematiques", key="numerique"),
        make_anomaly(service=first, check_name="thematiques", key="mobilite"),
    ]

    services = make_check().email_context(anomalies)["services"]

    assert [entry["service"] for entry in services] == [first, second]
    assert [item["anomaly"] for item in services[0]["anomalies"]] == [
        anomalies[2],
        anomalies[1],
    ]
    numerique = services[1]["anomalies"][0]
    assert numerique["category"] == ServiceCategory.objects.get(value="numerique").label
    assert numerique["subcategories"] == [
        ServiceSubCategory.objects.get(value=EQUIPEMENT).label
    ]


def test_rendered_email_with_the_thematiques_check(snapshot, settings):
    settings.ENVIRONMENT = "production"
    structure = make_structure(name="Association Exemple")
    service = make_service(structure, name="Atelier vélo")
    anomalies = [
        make_anomaly(id=201, service=service, check_name="thematiques", key="numerique")
    ]

    send_anomalies_notification(
        make_check(), structure, anomalies, ["albert@example.org"]
    )

    message = mail.outbox[0]
    assert message.subject == (
        "Améliorez la visibilité de vos services sur DORA"
        " et la plateforme de l’inclusion"
    )
    body = message.body
    assert "Elle ne correspond pas" in body
    assert "Elle correspond bien" in body
    assert body == snapshot


# Liste des contrôles et commande


def test_check_is_in_the_list_and_found_by_its_name():
    assert [type(check) for check in checks.CHECKS] == [ThematiquesCheck]
    assert checks.find("thematiques") is checks.CHECKS[0]
    assert checks.find("inconnu") is None


def test_audit_command_end_to_end(check_list, prompt, fake_anthropic):
    client = fake_anthropic(mobility_only(prompt))
    check_list.append(make_check(client))
    structure = make_audited_structure()
    service = make_service(structure)

    call_command("audit", "--wet-run")

    # deux services éligibles : celui de la fabrique et le nôtre
    assert len(client.requests) == 2
    assert ThematiquesExtraction.objects.count() == 2
    assert Anomaly.objects.filter(
        service=service, check_name="thematiques", key="numerique"
    ).exists()
    assert mail.outbox == []

    call_command("audit", "--wet-run")

    # tout est déjà extrait : aucune nouvelle requête, aucune nouvelle anomalie
    assert len(client.batches) == 1
    assert Anomaly.objects.filter(service=service).count() == 1
