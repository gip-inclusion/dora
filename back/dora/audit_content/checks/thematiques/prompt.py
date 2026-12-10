"""Assemblage du prompt du contrôle `thematiques` à partir de `category.md`."""

from .comparison import CATEGORY_PATH, parse_categories, prompt_hash
from .extraction import SYSTEM_PROMPT, Prompt, output_schema, system_prompt


def load_prompt() -> Prompt:
    categories_markdown = CATEGORY_PATH.read_text(encoding="utf-8")
    slugs = list(parse_categories(categories_markdown))
    schema = output_schema(slugs)
    return Prompt(
        system=system_prompt(categories_markdown),
        schema=schema,
        slugs=slugs,
        hash=prompt_hash(
            system_prompt=SYSTEM_PROMPT,
            schema=schema,
            categories_markdown=categories_markdown,
        ),
    )
