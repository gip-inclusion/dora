"""Destinataires des signalements d'un service DORA (V21)."""

from dora.core.test_utils import make_published_service, make_structure, make_user

FEEDBACK = {
    "reasons": ["information-incorrecte"],
    "notify_support": False,
    "details": "Les horaires ont changé",
}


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


def test_inactive_editor_does_not_receive_feedback(api_client, mailoutbox):
    structure = make_structure()
    admin = make_user(structure=structure, is_admin=True)
    editor = make_user(structure=structure, is_active=False)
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
