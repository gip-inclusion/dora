"""Extraction des thématiques d'un texte par le modèle.

Porté de `thematiques.py` (data-inclusion/explo-thematiques) : prompt système,
message utilisateur, schéma de sortie, lecture des résultats, localisation des
citations et envoi par lots. L'échantillonnage, la base SQLite et la revue en
ligne de commande n'ont pas été repris.
"""

import json
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from django.conf import settings
from django.db import transaction

from dora.audit_content.models import ThematiquesExtraction

logger = logging.getLogger(__name__)

# Le modèle note chaque catégorie : `none` n'est pas enregistré.
SUPPORTS = ("clear", "plausible")
NO_SUPPORT = "none"

SYSTEM_PROMPT = """\
You review the description of a social-inclusion service (in French) and \
rate, for every category of help, how far the text supports listing the \
service under it.

You receive the name (nom) and the description of one service, and the list \
of categories below. The ratings are used to find categories a service was \
listed under by mistake, so be generous: when in doubt between two levels, \
pick the higher one.

Rate each category with one of:
- `clear`: the service offers help on it, and the text says so.
- `plausible`: the text relates to the category and the service could \
reasonably be listed under it: the help is implied or indirect, it is a small \
part of the offer, or the passage could as well belong to a neighbouring \
category.
- `none`: nothing in the name or the description relates to the category.

Rules:
- Rate every category, each on its own. Categories overlap, those about \
employment in particular: when a passage could belong to two neighbouring \
categories, rate both, do not choose between them.
- A plain list of the topics a service helps with counts as `clear` for each \
topic listed.
- A topic mentioned as something else than help is `none`. Example: "Le \
permis de conduire serait un plus" in a job offer does not relate the service \
to mobility.
- Judge only from the name and the description. Do not guess from the kind of \
structure the service seems to come from.
- Set `informative` to false when the text is too short, vague or generic to \
tell what the service offers. In that case rate every category `none`.
- For each category rated `clear` or `plausible`, give one or more quotes \
supporting it. A quote is copied verbatim, character for character, from the \
name or the description. Keep each quote short (a phrase, 15 words at most). \
Never paraphrase and never repeat the whole text. For a category rated \
`none`, give no quote.

Categories:

{categories}
"""

# Le modèle reçoit le nom et la description du service, jamais les thématiques
# qu'il porte.
USER_TEMPLATE = "nom: {nom}\n\ndescription:\n{description}"

# La réflexion du modèle compte dans `max_tokens`.
MAX_TOKENS = 8000
POLL_INTERVAL_SECONDS = 30


class Text(NamedTuple):
    """Le texte d'un service : ce que le modèle en voit."""

    name: str | None
    description: str | None


@dataclass(frozen=True)
class Prompt:
    """Tout ce qui, hors du texte, détermine une extraction."""

    system: str
    schema: dict
    slugs: list[str]
    hash: str


@dataclass(frozen=True)
class ParsedResult:
    informative: bool | None = None
    ratings: dict[str, str] = field(default_factory=dict)
    quotes: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""


@dataclass
class BatchOutcome:
    submitted: int = 0
    extracted: int = 0
    failed: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class MissingApiKey(Exception):
    def __init__(self):
        super().__init__(
            "ANTHROPIC_API_KEY n'est pas définie : impossible d'extraire les "
            "thématiques des textes qui ne l'ont pas encore été."
        )


def user_message(*, name: str | None, description: str | None) -> str:
    """Message envoyé au modèle pour un service, espaces de début et de fin retirés."""
    return USER_TEMPLATE.format(
        nom=(name or "").strip(), description=(description or "").strip()
    )


def system_prompt(categories_markdown: str) -> str:
    return SYSTEM_PROMPT.replace("{categories}", categories_markdown)


def output_schema(slugs: list[str]) -> dict:
    """Une note par catégorie : une propriété par valeur, pour qu'aucune ne soit
    omise ni répétée.

    Les citations forment une liste à plat à côté des notes : un objet imbriqué
    par catégorie donne une grammaire que l'API refuse, car trop grande.
    """
    rating = {"type": "string", "enum": [*SUPPORTS, NO_SUPPORT]}
    return {
        "type": "object",
        "properties": {
            "informative": {"type": "boolean"},
            "ratings": {
                "type": "object",
                "properties": {slug: rating for slug in slugs},
                "required": list(slugs),
                "additionalProperties": False,
            },
            "quotes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "enum": list(slugs)},
                        "text": {"type": "string"},
                    },
                    "required": ["category", "text"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["informative", "ratings", "quotes"],
        "additionalProperties": False,
    }


def build_request(*, custom_id: str, text: Text, model: str, prompt: Prompt) -> dict:
    """Une requête du lot. Seuls le nom et la description atteignent le modèle."""
    return {
        "custom_id": custom_id,
        "params": {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "system": prompt.system,
            "messages": [
                {
                    "role": "user",
                    "content": user_message(
                        name=text.name, description=text.description
                    ),
                }
            ],
            "output_config": {
                "effort": "medium",
                "format": {"type": "json_schema", "schema": prompt.schema},
            },
        },
    }


def locate_quote(*, quote: str, name: str, description: str) -> dict[str, Any]:
    """Cherche la citation dans la description puis dans le nom ; à défaut, sans
    tenir compte des différences d'espaces. Une citation introuvable est gardée."""
    fields = (("description", description), ("name", name))
    for field_name, text in fields:
        start = text.find(quote)
        if start >= 0:
            return {
                "text": quote,
                "found": True,
                "field": field_name,
                "start": start,
                "end": start + len(quote),
            }
    tokens = quote.split()
    if tokens:
        pattern = re.compile(r"\s+".join(re.escape(token) for token in tokens))
        for field_name, text in fields:
            match = pattern.search(text)
            if match:
                return {
                    "text": quote,
                    "found": True,
                    "field": field_name,
                    "start": match.start(),
                    "end": match.end(),
                }
    return {"text": quote, "found": False, "field": None, "start": None, "end": None}


def parse_result(result, *, text: Text, slugs: list[str]) -> ParsedResult:
    """Lit le résultat d'une requête du lot."""
    if result.type != "succeeded":
        detail = getattr(getattr(result, "error", None), "error", None)
        return ParsedResult(error=f"{result.type}: {detail}" if detail else result.type)
    message = result.message
    if message.stop_reason != "end_turn":
        return ParsedResult(error=f"stop_reason: {message.stop_reason}")

    name = (text.name or "").strip()
    description = (text.description or "").strip()
    output = next(
        (block.text for block in message.content if block.type == "text"), None
    )
    try:
        data = json.loads(output)
        informative = data["informative"]
        if not isinstance(informative, bool):
            raise ValueError(f"informative is not a boolean: {informative!r}")
        rated = data["ratings"]
        if set(rated) != set(slugs):
            raise ValueError(
                f"ratings for {sorted(set(rated) ^ set(slugs))} missing or unknown"
            )
        ratings = {}
        for category, support in rated.items():
            if support == NO_SUPPORT:
                continue
            if support not in SUPPORTS:
                raise ValueError(f"unknown support {support!r}")
            ratings[category] = support
        # les citations données pour une catégorie notée `none` sont écartées
        quotes = [
            {"category": quote["category"]}
            | locate_quote(quote=quote["text"], name=name, description=description)
            for quote in data["quotes"]
            if quote["category"] in ratings
        ]
    except (TypeError, KeyError, ValueError) as error:
        return ParsedResult(error=f"invalid output: {error!r}")

    if not informative:
        return ParsedResult(informative=False)
    return ParsedResult(informative=True, ratings=ratings, quotes=quotes)


def default_client():
    """Le client Anthropic, construit seulement quand il y a des textes à extraire."""
    if not settings.ANTHROPIC_API_KEY:
        raise MissingApiKey()

    import anthropic  # noqa: PLC0415 : inutile de le charger sans extraction

    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)


def stored_extractions(
    text_hashes, *, model: str, prompt_hash: str
) -> dict[str, ThematiquesExtraction]:
    """Extractions enregistrées pour ces textes, ce modèle et ce prompt, par
    empreinte de texte ; celles en échec comprises."""
    return {
        extraction.text_hash: extraction
        for extraction in ThematiquesExtraction.objects.filter(
            text_hash__in=list(text_hashes), model=model, prompt_hash=prompt_hash
        )
    }


def missing_texts(
    texts: Mapping[str, Text], *, model: str, prompt_hash: str
) -> dict[str, Text]:
    """Textes sans extraction réussie : jamais extraits, ou dont l'extraction a
    échoué et doit être retentée."""
    stored = stored_extractions(texts, model=model, prompt_hash=prompt_hash)
    return {
        text_hash: text
        for text_hash, text in texts.items()
        if text_hash not in stored or stored[text_hash].error
    }


def _store(*, text_hash: str, model: str, prompt_hash: str, parsed: ParsedResult):
    ThematiquesExtraction.objects.update_or_create(
        text_hash=text_hash,
        model=model,
        prompt_hash=prompt_hash,
        defaults={
            "informative": parsed.informative,
            "ratings": parsed.ratings,
            "quotes": parsed.quotes,
            "error": parsed.error,
        },
    )


def extract_missing(
    texts: Mapping[str, Text],
    *,
    model: str,
    prompt: Prompt,
    client_factory: Callable[[], Any] = default_client,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval: float = POLL_INTERVAL_SECONDS,
) -> BatchOutcome:
    """Extrait en un lot les textes qui n'ont pas d'extraction réussie, attend la
    fin du lot et enregistre tous les résultats en une transaction.

    L'identifiant du lot n'est pas conservé : un lancement interrompu repart de
    zéro et soumet à nouveau.
    """
    missing = missing_texts(texts, model=model, prompt_hash=prompt.hash)
    if not missing:
        return BatchOutcome()

    client = client_factory()
    # La position identifie une requête : un `custom_id` est limité à 64
    # caractères, la longueur exacte d'une empreinte.
    ordered = list(missing.items())
    batch = client.messages.batches.create(
        requests=[
            build_request(
                custom_id=str(position), text=text, model=model, prompt=prompt
            )
            for position, (_, text) in enumerate(ordered)
        ]
    )
    # L'identifiant n'est pas conservé en base : c'est cette ligne qui permet de
    # retrouver le lot si la commande est interrompue pendant l'attente.
    logger.info("Lot %s soumis : %d requêtes", batch.id, len(ordered))
    while batch.processing_status != "ended":
        sleep(poll_interval)
        batch = client.messages.batches.retrieve(batch.id)
        counts = batch.request_counts
        logger.info(
            "Lot %s : %d en cours, %d réussies, %d en erreur",
            batch.id,
            counts.processing,
            counts.succeeded,
            counts.errored,
        )

    outcome = BatchOutcome(submitted=len(ordered))
    parsed_results: dict[str, ParsedResult] = {}
    for entry in client.messages.batches.results(batch.id):
        text_hash, text = ordered[int(entry.custom_id)]
        if entry.result.type == "succeeded":
            usage = entry.result.message.usage
            outcome.input_tokens += usage.input_tokens
            outcome.output_tokens += usage.output_tokens
        parsed_results[text_hash] = parse_result(
            entry.result, text=text, slugs=prompt.slugs
        )

    with transaction.atomic():
        for text_hash, _ in ordered:
            # une requête absente des résultats est un échec elle aussi
            parsed = parsed_results.get(
                text_hash, ParsedResult(error="no result returned")
            )
            _store(
                text_hash=text_hash,
                model=model,
                prompt_hash=prompt.hash,
                parsed=parsed,
            )
            if parsed.error:
                outcome.failed += 1
            else:
                outcome.extracted += 1

    return outcome
