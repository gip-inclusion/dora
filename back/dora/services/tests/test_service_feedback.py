"""Destinataires des signalements d'un service DORA (V21).

Les structures des tests de repli gardent un membre : sans aucun membre, la
structure serait orpheline et ses services invisibles pour l'auteur du signalement.
"""

from unittest.mock import patch

import pytest

from dora.core.test_utils import make_published_service, make_structure, make_user
from dora.data_inclusion.test_utils import FakeDataInclusionClient, make_di_service_data

FEEDBACK = {
    "reasons": ["information-incorrecte"],
    "notify_support": False,
    "details": "Les horaires ont changé",
}

EDIT_LINK = "/editer"


def post_feedback(api_client, service):
    reporter = make_user()
    api_client.force_authenticate(user=reporter)
    response = api_client.post(
        f"/services/{service.slug}/feedback/", FEEDBACK, format="json"
    )
    assert response.status_code == 201


def test_former_editor_removed_from_structure_does_not_receive_feedback(
    api_client, mailoutbox
):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    former_editor = make_user(structure=structure)
    service = make_published_service(structure=structure, last_editor=former_editor)
    structure.membership.get(user=former_editor).delete()

    post_feedback(api_client, service)

    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [admin.email]


@pytest.mark.parametrize(
    "editor_state", [{"is_active": False}, {"is_valid": False}], ids=str
)
def test_inactive_or_unvalidated_editor_does_not_receive_feedback(
    api_client, mailoutbox, editor_state
):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    editor = make_user(structure=structure, **editor_state)
    service = make_published_service(structure=structure, last_editor=editor)

    post_feedback(api_client, service)

    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [admin.email]


def test_editor_still_member_receives_feedback(api_client, mailoutbox):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    editor = make_user(structure=structure)
    service = make_published_service(structure=structure, last_editor=editor)

    post_feedback(api_client, service)

    assert len(mailoutbox) == 1
    assert set(mailoutbox[0].to) == {admin.email, editor.email}
    assert not mailoutbox[0].bcc
    assert EDIT_LINK in mailoutbox[0].body


def test_feedback_falls_back_to_members(api_client, mailoutbox, settings):
    structure = make_structure(email="structure@example.com")
    member = make_user(structure=structure)
    make_user(structure=structure, is_active=False)
    former_editor = make_user(structure=structure)
    service = make_published_service(
        structure=structure,
        last_editor=former_editor,
        contact_email="contact@example.com",
    )
    structure.membership.get(user=former_editor).delete()

    post_feedback(api_client, service)

    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [member.email]
    assert mailoutbox[0].bcc == [settings.SUPPORT_EMAIL]
    assert EDIT_LINK in mailoutbox[0].body


def test_feedback_falls_back_to_service_contact_email(api_client, mailoutbox, settings):
    structure = make_structure(email="structure@example.com")
    make_user(structure=structure, is_valid=False)
    service = make_published_service(
        structure=structure, contact_email="contact@example.com"
    )

    post_feedback(api_client, service)

    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ["contact@example.com"]
    assert mailoutbox[0].bcc == [settings.SUPPORT_EMAIL]
    assert EDIT_LINK not in mailoutbox[0].body


def test_feedback_falls_back_to_structure_email(api_client, mailoutbox, settings):
    structure = make_structure(email="structure@example.com")
    make_user(structure=structure, is_valid=False)
    service = make_published_service(structure=structure, contact_email="")

    post_feedback(api_client, service)

    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ["structure@example.com"]
    assert mailoutbox[0].bcc == [settings.SUPPORT_EMAIL]
    assert EDIT_LINK not in mailoutbox[0].body


def test_feedback_without_any_recipient_goes_to_support(
    api_client, mailoutbox, settings
):
    structure = make_structure(email="")
    make_user(structure=structure, is_valid=False)
    service = make_published_service(structure=structure, contact_email="")

    post_feedback(api_client, service)

    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == []
    assert mailoutbox[0].bcc == [settings.SUPPORT_EMAIL]


def test_di_feedback_has_no_edit_link(api_client, mailoutbox):
    di_service = make_di_service_data(courriel="contact@example.com")
    api_client.force_authenticate(user=make_user())

    with patch(
        "dora.data_inclusion.di_client_factory",
        return_value=FakeDataInclusionClient(services=[di_service]),
    ):
        response = api_client.post(
            f"/services-di/{di_service['id']}/feedback/", FEEDBACK, format="json"
        )

    assert response.status_code == 201
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ["contact@example.com"]
    assert EDIT_LINK not in mailoutbox[0].body
