import json

import pytest

from dora.audit_content.checks.thematiques import extraction
from dora.audit_content.checks.thematiques.comparison import text_hash
from dora.audit_content.checks.thematiques.extraction import (
    MissingApiKey,
    Text,
    build_request,
    extract_missing,
    locate_quote,
    parse_result,
)
from dora.audit_content.checks.thematiques.prompt import load_prompt
from dora.audit_content.models import ThematiquesExtraction

from .conftest import errored_result, model_output, succeeded_result
from .factories import make_extraction

MODEL = "claude-haiku-5-5"

NAME = "Atelier mobilité"
DESCRIPTION = "Nous préparons au permis de conduire.\nUn ordinateur est disponible."


@pytest.fixture
def prompt():
    return load_prompt()


def texts_of(*pairs):
    """Textes à extraire, par empreinte, comme le contrôle les prépare."""
    return {
        text_hash(name=name, description=description): Text(name, description)
        for name, description in pairs
    }


def never_called():
    raise AssertionError("le client ne devrait pas être construit")


def no_sleep(seconds):
    pass


def run(texts, prompt, client, **kwargs):
    return extract_missing(
        texts,
        model=MODEL,
        prompt=prompt,
        client_factory=lambda: client,
        sleep=no_sleep,
        **kwargs,
    )


# Prompt


def test_prompt_carries_the_category_descriptions(prompt):
    assert len(prompt.slugs) == 16
    assert "## mobilite — Mobilité" in prompt.system
    assert "Faciliter les déplacements de la personne" in prompt.system
    assert "{categories}" not in prompt.system
    assert len(prompt.hash) == 64


def test_schema_asks_for_one_rating_per_category(prompt):
    ratings = prompt.schema["properties"]["ratings"]

    assert set(ratings["properties"]) == set(prompt.slugs)
    assert ratings["required"] == prompt.slugs
    assert ratings["properties"]["mobilite"]["enum"] == ["clear", "plausible", "none"]


# Requête


def test_request_carries_name_and_description_only(prompt):
    request = build_request(
        custom_id="3",
        text=Text(NAME, DESCRIPTION),
        model=MODEL,
        prompt=prompt,
    )

    assert request["custom_id"] == "3"
    params = request["params"]
    assert params["model"] == MODEL
    assert params["system"] == prompt.system
    assert params["messages"] == [
        {"role": "user", "content": f"nom: {NAME}\n\ndescription:\n{DESCRIPTION}"}
    ]
    assert params["output_config"]["format"] == {
        "type": "json_schema",
        "schema": prompt.schema,
    }


def test_requests_are_identified_by_position_and_hide_carried_categories(
    prompt, fake_anthropic
):
    client = fake_anthropic(lambda request: None)
    texts = texts_of((NAME, DESCRIPTION), ("Autre atelier", "Une autre description."))

    run(texts, prompt, client)

    assert [request["custom_id"] for request in client.requests] == ["0", "1"]
    for request in client.requests:
        # le texte d'un service n'évoque pas la santé : si le mot apparaît dans
        # le message utilisateur, c'est qu'une thématique portée a fuité
        assert "sante" not in request["params"]["messages"][0]["content"]


# Lecture d'un résultat


def test_parsing_a_valid_result(prompt):
    output = model_output(
        prompt.slugs,
        ratings={"mobilite": "clear", "numerique": "plausible"},
        quotes=[
            ("mobilite", "permis de conduire"),
            ("numerique", "Un ordinateur est disponible"),
        ],
    )

    parsed = parse_result(
        succeeded_result(output),
        text=Text(NAME, DESCRIPTION),
        slugs=prompt.slugs,
    )

    assert parsed.error == ""
    assert parsed.informative is True
    # une catégorie notée `none` n'est pas enregistrée
    assert parsed.ratings == {"mobilite": "clear", "numerique": "plausible"}
    start = DESCRIPTION.index("permis de conduire")
    assert parsed.quotes[0] == {
        "category": "mobilite",
        "text": "permis de conduire",
        "found": True,
        "field": "description",
        "start": start,
        "end": start + len("permis de conduire"),
    }
    assert parsed.quotes[1]["category"] == "numerique"


def test_parsing_an_uninformative_result_keeps_no_rating(prompt):
    output = model_output(
        prompt.slugs, informative=False, ratings={"mobilite": "plausible"}
    )

    parsed = parse_result(
        succeeded_result(output), text=Text(NAME, DESCRIPTION), slugs=prompt.slugs
    )

    assert parsed.error == ""
    assert parsed.informative is False
    assert parsed.ratings == {}
    assert parsed.quotes == []


def test_quotes_given_for_a_category_rated_none_are_dropped(prompt):
    output = model_output(prompt.slugs, quotes=[("mobilite", "permis de conduire")])

    parsed = parse_result(
        succeeded_result(output), text=Text(NAME, DESCRIPTION), slugs=prompt.slugs
    )

    assert parsed.error == ""
    assert parsed.quotes == []


def invalid_json(slugs):
    return "ceci n'est pas du JSON"


def unknown_category(slugs):
    output = model_output(slugs)
    output["ratings"]["astrologie"] = "clear"
    return output


def missing_rating(slugs):
    output = model_output(slugs)
    del output["ratings"]["mobilite"]
    return output


def unknown_rating(slugs):
    return model_output(slugs, ratings={"mobilite": "peut-être"})


def informative_not_a_boolean(slugs):
    return model_output(slugs) | {"informative": "oui"}


def missing_quotes(slugs):
    output = model_output(slugs)
    del output["quotes"]
    return output


@pytest.mark.parametrize(
    "make_output",
    [
        invalid_json,
        unknown_category,
        missing_rating,
        unknown_rating,
        informative_not_a_boolean,
        missing_quotes,
    ],
)
def test_parsing_an_invalid_output_gives_an_error(prompt, make_output):
    parsed = parse_result(
        succeeded_result(make_output(prompt.slugs)),
        text=Text(NAME, DESCRIPTION),
        slugs=prompt.slugs,
    )

    assert parsed.error.startswith("invalid output")
    assert parsed.informative is None
    assert parsed.ratings == {}


def test_parsing_an_errored_result_gives_an_error(prompt):
    parsed = parse_result(
        errored_result("overloaded_error"),
        text=Text(NAME, DESCRIPTION),
        slugs=prompt.slugs,
    )

    assert parsed.error == "errored: overloaded_error"
    assert parsed.informative is None


def test_parsing_a_truncated_answer_gives_an_error(prompt):
    parsed = parse_result(
        succeeded_result(model_output(prompt.slugs), stop="max_tokens"),
        text=Text(NAME, DESCRIPTION),
        slugs=prompt.slugs,
    )

    assert parsed.error == "stop_reason: max_tokens"


# Localisation des citations


def test_quote_found_in_the_description():
    located = locate_quote(quote="permis", name=NAME, description=DESCRIPTION)

    start = DESCRIPTION.index("permis")
    assert located == {
        "text": "permis",
        "found": True,
        "field": "description",
        "start": start,
        "end": start + len("permis"),
    }


def test_quote_found_in_the_name():
    located = locate_quote(quote="Atelier", name=NAME, description=DESCRIPTION)

    assert located["found"] is True
    assert located["field"] == "name"
    assert (located["start"], located["end"]) == (0, len("Atelier"))


def test_quote_found_despite_different_whitespace():
    located = locate_quote(
        quote="permis de conduire. Un ordinateur",
        name=NAME,
        description=DESCRIPTION,
    )

    assert located["found"] is True
    assert DESCRIPTION[located["start"] : located["end"]] == (
        "permis de conduire.\nUn ordinateur"
    )


def test_quote_not_found_is_kept_and_flagged():
    located = locate_quote(quote="code de la route", name=NAME, description=DESCRIPTION)

    assert located == {
        "text": "code de la route",
        "found": False,
        "field": None,
        "start": None,
        "end": None,
    }


# Lot


def all_none(prompt):
    return lambda request: succeeded_result(model_output(prompt.slugs))


def test_texts_are_extracted_and_stored(prompt, fake_anthropic):
    client = fake_anthropic(
        lambda request: succeeded_result(
            model_output(prompt.slugs, ratings={"mobilite": "clear"})
        )
    )
    texts = texts_of((NAME, DESCRIPTION))

    outcome = run(texts, prompt, client)

    assert (outcome.submitted, outcome.extracted, outcome.failed) == (1, 1, 0)
    stored = ThematiquesExtraction.objects.get()
    assert stored.text_hash == next(iter(texts))
    assert stored.model == MODEL
    assert stored.prompt_hash == prompt.hash
    assert stored.informative is True
    assert stored.ratings == {"mobilite": "clear"}
    assert stored.error == ""


def test_a_stored_extraction_is_not_submitted_again(prompt, fake_anthropic):
    client = fake_anthropic(all_none(prompt))
    texts = texts_of((NAME, DESCRIPTION))
    make_extraction(text_hash=next(iter(texts)), model=MODEL, prompt_hash=prompt.hash)

    outcome = extract_missing(
        texts,
        model=MODEL,
        prompt=prompt,
        client_factory=never_called,
        sleep=no_sleep,
    )

    assert outcome.submitted == 0
    assert client.batches == []
    assert ThematiquesExtraction.objects.count() == 1


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param({"model": "claude-autre"}, id="other-model"),
        pytest.param({"prompt_hash": "f" * 64}, id="other-prompt"),
    ],
)
def test_an_extraction_for_another_model_or_prompt_does_not_count(
    prompt, fake_anthropic, stored
):
    client = fake_anthropic(all_none(prompt))
    texts = texts_of((NAME, DESCRIPTION))
    make_extraction(
        **{
            "text_hash": next(iter(texts)),
            "model": MODEL,
            "prompt_hash": prompt.hash,
        }
        | stored
    )

    outcome = run(texts, prompt, client)

    assert outcome.submitted == 1
    assert ThematiquesExtraction.objects.count() == 2


def test_a_failed_request_is_stored_with_its_error_and_resubmitted(
    prompt, fake_anthropic
):
    texts = texts_of((NAME, DESCRIPTION))

    outcome = run(texts, prompt, fake_anthropic(lambda request: errored_result()))

    assert (outcome.extracted, outcome.failed) == (0, 1)
    stored = ThematiquesExtraction.objects.get()
    assert stored.error == "errored: overloaded_error"
    assert stored.informative is None

    outcome = run(texts, prompt, fake_anthropic(all_none(prompt)))

    assert (outcome.submitted, outcome.extracted, outcome.failed) == (1, 1, 0)
    stored = ThematiquesExtraction.objects.get()
    assert stored.error == ""
    assert stored.informative is True


def test_a_request_without_result_is_a_failure(prompt, fake_anthropic):
    outcome = run(
        texts_of((NAME, DESCRIPTION)), prompt, fake_anthropic(lambda request: None)
    )

    assert outcome.failed == 1
    assert ThematiquesExtraction.objects.get().error == "no result returned"


def test_results_are_stored_in_one_transaction(prompt, fake_anthropic, monkeypatch):
    texts = texts_of((NAME, DESCRIPTION), ("Autre atelier", "Une autre description."))
    store_one = extraction._store
    calls = []

    def failing_store(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise RuntimeError("panne")
        return store_one(**kwargs)

    monkeypatch.setattr(extraction, "_store", failing_store)

    with pytest.raises(RuntimeError):
        run(texts, prompt, fake_anthropic(all_none(prompt)))

    assert not ThematiquesExtraction.objects.exists()


def test_the_batch_is_polled_until_it_ends(prompt, fake_anthropic):
    client = fake_anthropic(all_none(prompt), polls=3)
    sleeps = []

    extract_missing(
        texts_of((NAME, DESCRIPTION)),
        model=MODEL,
        prompt=prompt,
        client_factory=lambda: client,
        sleep=sleeps.append,
        poll_interval=30,
    )

    assert client.retrieve_calls == 3
    assert sleeps == [30, 30, 30]
    assert ThematiquesExtraction.objects.count() == 1


def test_the_batch_id_and_its_progress_are_logged(prompt, fake_anthropic, caplog):
    client = fake_anthropic(all_none(prompt), polls=2)

    with caplog.at_level("INFO", logger=extraction.logger.name):
        run(
            texts_of((NAME, DESCRIPTION), ("Autre atelier", DESCRIPTION)),
            prompt,
            client,
        )

    # l'identifiant permet de retrouver le lot si la commande est interrompue
    submitted, *polls = caplog.messages
    assert "batch_1" in submitted
    assert "2 requêtes" in submitted
    assert len(polls) == 2
    assert all("batch_1" in poll and "en cours" in poll for poll in polls)


def test_usage_is_returned(prompt, fake_anthropic):
    client = fake_anthropic(
        lambda request: succeeded_result(
            model_output(prompt.slugs), input_tokens=2000, output_tokens=1000
        )
    )
    texts = texts_of((NAME, DESCRIPTION), ("Autre atelier", "Une autre description."))

    outcome = run(texts, prompt, client)

    assert (outcome.input_tokens, outcome.output_tokens) == (4000, 2000)


# Clé d'API


def test_missing_api_key_is_a_clear_error_when_texts_are_to_extract(prompt, settings):
    settings.ANTHROPIC_API_KEY = None

    with pytest.raises(MissingApiKey, match="ANTHROPIC_API_KEY"):
        extract_missing(
            texts_of((NAME, DESCRIPTION)), model=MODEL, prompt=prompt, sleep=no_sleep
        )

    assert not ThematiquesExtraction.objects.exists()


def test_missing_api_key_does_not_matter_without_text_to_extract(prompt, settings):
    settings.ANTHROPIC_API_KEY = None
    texts = texts_of((NAME, DESCRIPTION))
    make_extraction(text_hash=next(iter(texts)), model=MODEL, prompt_hash=prompt.hash)

    outcome = extract_missing(texts, model=MODEL, prompt=prompt, sleep=no_sleep)

    assert outcome.submitted == 0


def test_request_schema_is_valid_json(prompt):
    # le schéma part tel quel dans la requête : il doit être sérialisable
    assert json.loads(json.dumps(prompt.schema)) == prompt.schema
