"""Assemblage du prompt du contrôle `thematiques` à partir du schéma data·inclusion."""

from data_inclusion.schema.v1 import Categorie, Thematique

from .comparison import prompt_hash
from .extraction import SYSTEM_PROMPT, Prompt, output_schema, system_prompt


def categories_markdown() -> str:
    """Les catégories du schéma data·inclusion, chacune avec les besoins qu'elle
    couvre.

    Le schéma ne décrit pas ses catégories : ce sont les libellés de leurs
    thématiques (`<catégorie>--<besoin>`) qui disent au modèle ce qu'elles
    recouvrent. Le paquet étant épinglé, ce texte ne change qu'avec lui.
    """
    blocks = []
    for categorie in Categorie:
        needs = [
            thematique.label
            for thematique in Thematique
            if thematique.value.split("--")[0] == categorie.value
        ]
        blocks.append(
            f"## {categorie.value} — {categorie.label}\n\n"
            + "\n".join(f"- {need}" for need in needs)
        )
    return "\n\n".join(blocks) + "\n"


def load_prompt() -> Prompt:
    categories = categories_markdown()
    slugs = [categorie.value for categorie in Categorie]
    schema = output_schema(slugs)
    return Prompt(
        system=system_prompt(categories),
        schema=schema,
        slugs=slugs,
        hash=prompt_hash(
            system_prompt=SYSTEM_PROMPT,
            schema=schema,
            categories_markdown=categories,
        ),
    )
