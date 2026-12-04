"""
Garde-fou pour `back/tools/datanymizer-config.yml`.

Échoue dès qu'un modèle ou champ potentiellement porteur de PII n'est pas
couvert par une règle d'anonymisation, exclu via `filter.except`, ou déclaré
comme faux positif dans `PII_FIELD_FALSE_POSITIVES`.
"""

import fnmatch
import re
from pathlib import Path

import pytest
import yaml
from django.apps import apps
from django.db import connection

DATANYMIZER_CONFIG_PATH = (
    Path(__file__).resolve().parents[3] / "tools" / "datanymizer-config.yml"
)

# Champs dont le nom évoque du PII : exactement le mot, ou suffixe `_<mot>`.
PII_FIELD_PATTERN = re.compile(
    r"(^|_)("
    r"email|phone|telephone|first_name|last_name|contact_name|"
    r"ip_address|sub_pc|password|address\d*|adresse\d*"
    r")$"
)

# Champs qui matchent le motif mais ne contiennent pas de PII en pratique.
# Format : "<db_table>.<field_name>".
PII_FIELD_FALSE_POSITIVES: set[str] = {
    # Adresses postales institutionnelles (structures, services, SIRENE) :
    # ne relèvent pas du PII au sens strict.
    "structures_structure.address1",
    "structures_structure.address2",
    "services_service.address1",
    "services_service.address2",
    "sirene_establishment.address1",
    "sirene_establishment.address2",
}

# Tables django-otp (graines TOTP, codes de secours). Listées en dur : les
# modèles ne sont chargés que si `DJANGO_ADMIN_2FA_ENABLED` est actif.
OTP_TABLES = (
    "otp_totp_totpdevice",
    "otp_static_staticdevice",
    "otp_static_statictoken",
)

# Tables techniques autorisées dans `filter.except` même si absentes de
# `connection.introspection.django_table_names()`.
ALLOWED_EXTRA_EXCLUDED_TABLES = {"spatial_ref_sys"}


@pytest.fixture(scope="module")
def datanymizer_config() -> dict:
    with DATANYMIZER_CONFIG_PATH.open() as fh:
        return yaml.safe_load(fh)


def _except_patterns(config: dict) -> list[str]:
    return list((config.get("filter") or {}).get("except") or [])


def _is_wildcard(pattern: str) -> bool:
    return "*" in pattern or "?" in pattern


def _table_name(pattern: str) -> str:
    return pattern.split(".", 1)[-1]


def _is_excluded(table: str, patterns: list[str]) -> bool:
    qualified = f"public.{table}"
    return any(fnmatch.fnmatch(qualified, pattern) for pattern in patterns)


def test_datanymizer_config_covers_pii_fields(datanymizer_config):
    patterns = _except_patterns(datanymizer_config)
    rules_by_table = {
        entry["name"]: set((entry.get("rules") or {}).keys())
        for entry in datanymizer_config.get("tables") or []
    }

    uncovered: set[str] = set()
    for model in apps.get_models():
        table = model._meta.db_table
        if _is_excluded(table, patterns):
            continue
        for field in model._meta.fields:
            column = field.column
            qualified = f"{table}.{column}"
            if (
                PII_FIELD_PATTERN.search(column)
                and column not in rules_by_table.get(table, set())
                and qualified not in PII_FIELD_FALSE_POSITIVES
            ):
                uncovered.add(qualified)

    assert uncovered == set(), (
        f"Champs PII non couverts dans {DATANYMIZER_CONFIG_PATH.name}."
        + "Solutions : ajouter une règle d'anonymisation, exclure la "
        "table via `filter.except`, ou ajouter `<table>.<field>` à "
        "`PII_FIELD_FALSE_POSITIVES` si ce n'est pas du PII."
    )


def test_datanymizer_referenced_tables_exist(datanymizer_config):
    known = set(connection.introspection.django_table_names())
    exact_names = {
        _table_name(pattern)
        for pattern in _except_patterns(datanymizer_config)
        if not _is_wildcard(pattern)
    }

    bad = [
        f"filter.except: {entry}"
        for entry in sorted(exact_names - known - ALLOWED_EXTRA_EXCLUDED_TABLES)
    ] + [
        f"tables[].name: {entry['name']}"
        for entry in datanymizer_config.get("tables") or []
        if entry["name"] not in known
    ]

    assert not bad, (
        "Entrées qui ne correspondent à aucune table connue (typo ?) :\n"
        + "\n".join(f"  - {entry}" for entry in bad)
    )


@pytest.mark.parametrize("table", OTP_TABLES)
def test_datanymizer_skips_otp_tables(datanymizer_config, table):
    assert _is_excluded(table, _except_patterns(datanymizer_config))
    assert _is_excluded(table, datanymizer_config["filter"]["schema"]["except"])
