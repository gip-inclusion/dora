import pytest
from django.contrib import admin
from django.db import IntegrityError

from dora.core.test_utils import make_structure, make_user
from dora.users.models import STAFF_EMAIL_DOMAIN, User


def test_structure_to_join():
    user = make_user()

    assert user.structure_to_join(siret="12345678901234"), (
        "L'utilisateur devrait pouvoir rejoindre la structure"
    )
    assert user.structure_to_join(
        safir="02012",
    ), "L'utilisateur devrait pouvoir rejoindre cette agence FT"


def test_should_not_join_structure():
    user = make_user()
    structure = make_structure(putative_member=user)

    assert not user.structure_to_join(siret=structure.siret), (
        "L'utilisateur ne devrait pas pouvoir rejoindre la structure (invité)"
    )

    structure = make_structure(user=user)
    assert not user.structure_to_join(siret=structure.siret), (
        "L'utilisateur ne devrait pas pouvoir rejoindre la structure (membre)"
    )


def test_should_not_join_ft_agency():
    user = make_user()
    make_structure(putative_member=user, code_safir_ft="02012")

    assert not user.structure_to_join(safir="02012"), (
        "L'utilisateur ne devrait pas pouvoir rejoindre cette agence (invité)"
    )

    make_structure(user=user, code_safir_ft="02013")
    assert not user.structure_to_join(safir="02013"), (
        "L'utilisateur ne devrait pas pouvoir rejoindre cette agence (membre)"
    )


@pytest.mark.parametrize(
    "user_kwargs",
    [
        pytest.param({"is_staff": True}, id="active_staff"),
        pytest.param({"is_staff": True, "is_active": False}, id="inactive_staff"),
        pytest.param({}, id="not_staff"),
    ],
)
@pytest.mark.parametrize("email", ["agent@inclusion.gouv.fr", "agent@exemple.fr"])
def test_staff_email_domain(user_kwargs, email):
    must_fail = (
        user_kwargs.get("is_staff")
        and user_kwargs.get("is_active", True)
        and not email.endswith(f"@{STAFF_EMAIL_DOMAIN}")
    )

    if must_fail:
        with pytest.raises(IntegrityError):
            make_user(email=email, **user_kwargs)
    else:
        make_user(email=email, **user_kwargs)


@pytest.mark.parametrize(
    "email",
    [
        "agent@inclusion.gouv.fr.exemple.fr",
        "agent@sous.inclusion.gouv.fr",
        "agent.inclusion.gouv.fr@exemple.fr",
    ],
)
def test_staff_email_domain_rejects_lookalikes(email):
    with pytest.raises(IntegrityError):
        make_user(email=email, is_staff=True)


def test_admin_form_rejects_staff_with_external_email(rf, admin_user):
    user = make_user(email="agent@exemple.fr")
    request = rf.post("/")
    request.user = admin_user
    form_class = admin.site._registry[User].get_form(request, user, change=True)

    form = form_class(
        data={
            "email": user.email,
            "is_staff": "on",
            "is_active": "on",
            "date_joined_0": "2026-12-10",
            "date_joined_1": "12:00:00",
        },
        instance=user,
    )

    assert not form.is_valid()
    assert form.non_field_errors() == [
        "Cette adresse e-mail n’est pas autorisée pour un compte staff."
    ]
