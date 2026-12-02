from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from model_bakery import baker

from dora.core.test_utils import make_structure, make_structure_member, make_user
from dora.structures.models import (
    INVITATION_MAX_AGE,
    StructureMember,
    StructurePutativeMember,
)


def make_invitation(age, user=None, structure=None, **kwargs):
    invitation = baker.make(
        "StructurePutativeMember",
        user=user or make_user(),
        structure=structure or make_structure(),
        **{"invited_by_admin": True, "is_admin": True, **kwargs},
    )
    # `creation_date` est en `auto_now_add`, on ne peut la fixer qu'après coup
    StructurePutativeMember.objects.filter(pk=invitation.pk).update(
        creation_date=timezone.now() - age
    )
    return invitation


@pytest.fixture
def structure_with_admin():
    structure = make_structure()
    make_structure_member(user=make_user(), structure=structure, is_admin=True)
    return structure


def join_structure(api_client, user, structure):
    api_client.force_authenticate(user=user)
    return api_client.post(
        "/auth/join-structure/",
        {"structure_slug": structure.slug, "cgu_version": "20230805"},
        format="json",
    )


def test_valid_invitation_grants_membership(api_client, structure_with_admin):
    user = make_user()
    make_invitation(
        INVITATION_MAX_AGE - timedelta(days=1),
        user=user,
        structure=structure_with_admin,
    )

    response = join_structure(api_client, user, structure_with_admin)

    assert response.status_code == 200
    assert StructureMember.objects.get(
        user=user, structure=structure_with_admin
    ).is_admin
    assert not StructurePutativeMember.objects.filter(user=user).exists()


def test_expired_invitation_becomes_membership_request(
    api_client, structure_with_admin
):
    user = make_user()
    make_invitation(INVITATION_MAX_AGE, user=user, structure=structure_with_admin)

    response = join_structure(api_client, user, structure_with_admin)

    assert response.status_code == 200
    assert not StructureMember.objects.filter(
        user=user, structure=structure_with_admin
    ).exists()
    request = StructurePutativeMember.objects.get(
        user=user, structure=structure_with_admin
    )
    assert not request.invited_by_admin
    assert not request.is_admin


@pytest.mark.parametrize(
    "age,user_is_valid",
    [
        (INVITATION_MAX_AGE, True),
        (timedelta(days=730), True),
        # au-delà de 6 mois, `InvitedUsersTask` ne suit plus l'invitation
        (timedelta(days=200), False),
    ],
)
def test_command_deletes_expired_invitations(age, user_is_valid):
    invitation = make_invitation(age, user=make_user(is_valid=user_is_valid))

    call_command("delete_expired_invitations", "--wet-run")

    assert not StructurePutativeMember.objects.filter(pk=invitation.pk).exists()


@pytest.mark.parametrize(
    "make_kept",
    [
        pytest.param(
            lambda: make_invitation(INVITATION_MAX_AGE - timedelta(days=1)),
            id="recent-invitation",
        ),
        pytest.param(
            lambda: make_invitation(INVITATION_MAX_AGE, user=make_user(is_valid=False)),
            id="followed-by-invited-users-task",
        ),
        pytest.param(
            lambda: make_invitation(
                timedelta(days=365), invited_by_admin=False, is_admin=False
            ),
            id="membership-request",
        ),
    ],
)
def test_command_keeps_other_invitations(make_kept):
    invitation = make_kept()

    call_command("delete_expired_invitations", "--wet-run")

    assert StructurePutativeMember.objects.filter(pk=invitation.pk).exists()


def test_dry_run_deletes_nothing():
    invitation = make_invitation(INVITATION_MAX_AGE)

    call_command("delete_expired_invitations")

    assert StructurePutativeMember.objects.filter(pk=invitation.pk).exists()


def test_invitation_list_exposes_creation_date(api_client):
    admin = make_user()
    structure = make_structure()
    make_structure_member(user=admin, structure=structure, is_admin=True)
    invitation = make_invitation(timedelta(days=10), structure=structure)
    invitation.refresh_from_db()

    api_client.force_authenticate(user=admin)
    response = api_client.get(
        f"/structure-putative-members/?structure={structure.slug}"
    )

    assert response.status_code == 200
    [data] = response.data
    assert parse_datetime(data["creation_date"]) == invitation.creation_date


def test_resending_expired_invitation_renews_it(api_client, structure_with_admin):
    user = make_user()
    invitation = make_invitation(
        INVITATION_MAX_AGE, user=user, structure=structure_with_admin
    )
    admin = StructureMember.objects.get(
        structure=structure_with_admin, is_admin=True
    ).user

    api_client.force_authenticate(user=admin)
    response = api_client.post(
        f"/structure-putative-members/{invitation.pk}/resend-invite/"
    )

    assert response.status_code == 201
    join_structure(api_client, user, structure_with_admin)
    assert StructureMember.objects.get(
        user=user, structure=structure_with_admin
    ).is_admin
