# AGENTS.md

DORA (dora.inclusion.gouv.fr) : service public numérique de recensement et de mise à jour de l'offre d'insertion. Monorepo : `back/` (Django REST Framework), `front/` (SvelteKit), `analytics/` (dbt) ; l'installation de chaque partie est dans son README.

## Langue

Le projet est en français : commentaires, documentation, messages de commit, titres de PR. Le code (identifiants, noms de tests) est en anglais.

## Vérifications

Avant de proposer une modification, lancer ce que la CI vérifie dans la partie concernée :

- `back/` : `make quality` (compilation, ruff, `manage.py check`, migrations manquantes, djhtml) et `make test`. `make fix` corrige le formatage et le lint.
- `front/` : `npm run format:check`, `npm run lint`, `npm run test`, `npm run build`.
- `analytics/` : `dbt compile` et `make quality`.

## Back

- Nouveaux tests en pytest (fonctions, fixtures, `pytest.mark.parametrize`), pas en `unittest.TestCase`.
- Ne pas ajouter `@pytest.mark.django_db` : un hook de `dora/conftest.py` l'ajoute à tous les tests. `@pytest.mark.no_django_db` désactive l'accès à la base.

## Front

- Svelte 5 en mode runes uniquement (`$props()`, `$state()`…), jamais la syntaxe Svelte 4 (`export let`, `$:`).
- Les nouveaux appels à l'API passent par `src/lib/requests/`.
- Dans le texte affiché aux utilisateurs : apostrophe courbe (`’`), et espace fine insécable (U+202F, `&#8239;` en HTML) avant `:`, `;`, `!`, `?` et à l'intérieur des guillemets « ».

## Pull requests

Le titre d'une PR suit les conventional commits (vérifié par la CI), avec une portée facultative et un verbe à l'infinitif : `fix(services): corriger …`. Fusionnée en squash, il devient le message de commit.
