import pytest

from dora.audit_content.checks.thematiques.comparison import (
    CATEGORY_PATH,
    SetAside,
    carried_categories,
    compare,
    parse_categories,
    prompt_hash,
    set_aside,
    text_hash,
)
from dora.core.test_utils import make_model, make_published_service
from dora.services.models import ServiceCategory

from .factories import make_extraction

# Empreintes


def test_text_hash_ignores_surrounding_whitespace():
    assert text_hash(name="  Atelier\n", description="\n\tUn atelier.  ") == text_hash(
        name="Atelier", description="Un atelier."
    )


@pytest.mark.parametrize(
    ("name", "description"),
    [
        pytest.param("Atelier mobilité", "Un atelier.", id="other-name"),
        pytest.param("Atelier", "Un autre atelier.", id="other-description"),
        pytest.param("Atelier Un", "atelier.", id="text-moved-across-fields"),
        pytest.param("Atelier", "Un  atelier.", id="inner-whitespace"),
    ],
)
def test_text_hash_changes_with_the_name_or_the_description(name, description):
    assert text_hash(name=name, description=description) != text_hash(
        name="Atelier", description="Un atelier."
    )


def test_text_hash_accepts_a_missing_description():
    assert text_hash(name="Atelier", description=None) == text_hash(
        name="Atelier", description=""
    )


PROMPT = {
    "system_prompt": "Tu es un assistant.",
    "schema": {"type": "object", "properties": {"informative": {"type": "boolean"}}},
    "categories_markdown": "## mobilite — Mobilité\n\nSe déplacer.\n",
}


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"system_prompt": "Tu es un expert."}, id="system-prompt"),
        pytest.param({"schema": {"type": "object", "properties": {}}}, id="schema"),
        pytest.param(
            {"categories_markdown": "## mobilite — Mobilité\n\nSe déplacer mieux.\n"},
            id="category-md",
        ),
    ],
)
def test_prompt_hash_changes_with_each_of_its_parts(change):
    assert prompt_hash(**(PROMPT | change)) != prompt_hash(**PROMPT)


def test_prompt_hash_does_not_depend_on_the_order_of_the_schema_keys():
    reordered = dict(reversed(PROMPT["schema"].items()))

    assert prompt_hash(**(PROMPT | {"schema": reordered})) == prompt_hash(**PROMPT)


# Descriptions des catégories


def test_category_md_parses_into_the_16_category_slugs():
    categories = parse_categories(CATEGORY_PATH.read_text(encoding="utf-8"))

    assert len(categories) == 16
    assert categories["mobilite"] == "Mobilité"
    assert categories["souvrir-a-linternational"] == "S'ouvrir à l'international"
    assert set(
        ServiceCategory.objects.filter(value__in=categories).values_list(
            "value", flat=True
        )
    ) == set(categories)


# Comparaison


@pytest.mark.parametrize(
    ("ratings", "expected_keys"),
    [
        pytest.param({"numerique": "clear"}, ["mobilite"], id="none"),
        pytest.param(
            {"numerique": "clear", "mobilite": "plausible"}, [], id="plausible"
        ),
        pytest.param({"numerique": "clear", "mobilite": "clear"}, [], id="clear"),
        pytest.param({}, ["mobilite", "numerique"], id="all-none"),
        pytest.param(
            {"numerique": "clear", "mobilite": "clear", "sante": "clear"},
            [],
            id="rated-but-not-carried",
        ),
        pytest.param(
            {"sante": "clear"}, ["mobilite", "numerique"], id="only-not-carried-rated"
        ),
    ],
)
def test_carried_category_rated_none_is_a_anomaly(ratings, expected_keys):
    service = make_published_service(categories="mobilite,numerique")
    extraction = make_extraction(informative=True, ratings=ratings)

    anomalies = compare(service=service, extraction=extraction)

    assert [anomaly.key for anomaly in anomalies] == expected_keys
    assert all(anomaly.service_id == service.id for anomaly in anomalies)


def test_category_carried_through_a_subcategory_only_can_be_a_anomaly():
    service = make_published_service(
        categories="mobilite", subcategories="numerique--acquerir-un-equipement"
    )
    extraction = make_extraction(ratings={"mobilite": "clear"})

    anomalies = compare(service=service, extraction=extraction)

    assert [anomaly.key for anomaly in anomalies] == ["numerique"]


def test_uninformative_text_is_assessed_and_has_no_anomaly():
    service = make_published_service(categories="mobilite,numerique")
    extraction = make_extraction(informative=False, ratings={})

    assert compare(service=service, extraction=extraction) == []


@pytest.mark.parametrize(
    "make_failed_extraction",
    [
        pytest.param(lambda: None, id="no-extraction"),
        pytest.param(
            lambda: make_extraction(informative=None, error="JSON invalide"),
            id="extraction-error",
        ),
    ],
)
def test_failed_extraction_is_not_assessed(make_failed_extraction):
    service = make_published_service(categories="mobilite,numerique")

    assert compare(service=service, extraction=make_failed_extraction()) is None


# Catégories portées


def test_carried_categories_is_the_union_of_categories_and_subcategory_prefixes():
    service = make_published_service(
        categories="mobilite",
        subcategories="numerique--acquerir-un-equipement",
    )

    assert carried_categories(service) == {"mobilite", "numerique"}


def test_several_subcategories_in_one_category_carry_one_category():
    service = make_published_service(
        categories="mobilite",
        subcategories="mobilite--preparer-un-permis,mobilite--financer-ma-mobilite",
    )

    assert carried_categories(service) == {"mobilite"}


def test_category_without_subcategory_still_counts():
    service = make_published_service(
        categories="mobilite,sante",
        subcategories="mobilite--preparer-un-permis",
    )

    assert carried_categories(service) == {"mobilite", "sante"}


# Services mis de côté : évalués, mais sans anomalie


def test_service_with_two_categories_and_no_model_is_not_set_aside():
    service = make_published_service(categories="mobilite,numerique")

    assert set_aside(service) is None


def test_templated_service_is_set_aside_and_has_no_anomaly():
    service = make_published_service(
        categories="mobilite,numerique", model=make_model()
    )
    extraction = make_extraction(ratings={"mobilite": "clear"})

    assert set_aside(service) == SetAside.TEMPLATED
    assert compare(service=service, extraction=extraction) == []


def test_single_category_service_is_set_aside_and_has_no_anomaly():
    # plusieurs besoins, mais une seule thématique
    service = make_published_service(
        categories="mobilite",
        subcategories="mobilite--preparer-un-permis,mobilite--financer-ma-mobilite",
    )
    extraction = make_extraction(ratings={"numerique": "clear"})

    assert set_aside(service) == SetAside.SINGLE_CATEGORY
    assert compare(service=service, extraction=extraction) == []


def test_service_set_aside_is_still_not_assessed_without_extraction():
    service = make_published_service(categories="mobilite")

    assert compare(service=service, extraction=None) is None


def test_same_text_with_different_categories_gets_different_anomalies():
    first = make_published_service(categories="mobilite,numerique")
    second = make_published_service(categories="mobilite,sante")
    extraction = make_extraction(ratings={"mobilite": "clear"})

    first_anomalies = compare(service=first, extraction=extraction)
    second_anomalies = compare(service=second, extraction=extraction)

    assert [(f.service_id, f.key) for f in first_anomalies] == [(first.id, "numerique")]
    assert [(f.service_id, f.key) for f in second_anomalies] == [(second.id, "sante")]


def test_anomaly_details_hold_the_extraction_and_the_carried_subcategories():
    service = make_published_service(
        categories="mobilite,numerique",
        subcategories=(
            "mobilite--preparer-un-permis,mobilite--financer-ma-mobilite,"
            "numerique--acquerir-un-equipement"
        ),
    )
    extraction = make_extraction(ratings={"numerique": "plausible"})

    (anomaly,) = compare(service=service, extraction=extraction)

    assert anomaly.key == "mobilite"
    assert anomaly.details == {
        "extraction_id": extraction.id,
        "subcategories": [
            "mobilite--financer-ma-mobilite",
            "mobilite--preparer-un-permis",
        ],
    }
