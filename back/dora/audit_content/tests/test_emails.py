import html
import re

import pytest
from django.core import mail
from django.template.loader import render_to_string
from furl import furl

from dora.audit_content.emails import (
    render_notification_mjml,
    review_link,
    send_anomalies_notification,
)
from dora.core.test_utils import make_published_service, make_structure, make_user

from .factories import make_anomaly

# espace fine insécable (U+202F)
NNBSP = chr(0x202F)
# une espace ordinaire ou insécable (U+00A0) avant une ponctuation haute : à proscrire
WRONG_SPACE = re.compile(f"[ {chr(0xA0)}][:;!?]")


@pytest.fixture(autouse=True)
def email_settings(settings):
    settings.ENVIRONMENT = "production"
    settings.FRONTEND_URL = "https://dora.example.org"
    settings.NO_REPLY_EMAIL = "ne-pas-repondre@example.org"


@pytest.fixture
def structure():
    return make_structure(name="Association Exemple")


@pytest.fixture
def anomalies(structure):
    """Deux anomalies du contrôle factice, sur deux services de la structure."""
    return [
        make_anomaly(
            pk=101,
            service=make_published_service(structure=structure, name="Atelier vélo"),
            check_name="fake",
        ),
        make_anomaly(
            pk=102,
            service=make_published_service(structure=structure, name="Atelier code"),
            check_name="fake",
        ),
    ]


def review_links(body):
    """Liens vers la page de connexion présents dans le corps de l'e-mail."""
    hrefs = [html.unescape(href) for href in re.findall(r'href="([^"]+)"', body)]
    return [furl(href) for href in hrefs if "/auth/connexion" in href]


def without_comments(markup):
    return re.sub(r"<!--.*?-->", "", markup, flags=re.S)


def test_one_message_is_sent_to_all_recipients(fake_check, structure, anomalies):
    send_anomalies_notification(
        fake_check, structure, anomalies, ["zoe@example.org", "albert@example.org"]
    )

    (message,) = mail.outbox
    assert message.to == ["albert@example.org", "zoe@example.org"]
    assert message.cc == []
    assert message.bcc == []
    assert message.from_email == '"La plateforme DORA" <ne-pas-repondre@example.org>'
    assert message.content_subtype == "html"


def test_subject_template_and_context_come_from_the_check(
    fake_check, structure, anomalies
):
    send_anomalies_notification(
        fake_check, structure, anomalies, ["albert@example.org"]
    )

    (message,) = mail.outbox
    assert message.subject == "Objet factice"
    # le gabarit du contrôle, avec son contexte et la structure
    assert "E-mail factice" in message.body
    assert "pour Association Exemple" in message.body
    assert message.body.index("Atelier vélo") < message.body.index("Atelier code")


def test_each_anomaly_has_its_two_review_links(fake_check, structure, anomalies):
    admin = make_user(
        structure=structure,
        is_admin=True,
        first_name="Philibert",
        email="p@example.org",
    )

    send_anomalies_notification(fake_check, structure, anomalies, [admin.email])

    body = mail.outbox[0].body
    links = review_links(body)
    assert sorted(link.args["next"] for link in links) == [
        "/audit/101?action=conserver",
        "/audit/101?action=retirer",
        "/audit/102?action=conserver",
        "/audit/102?action=retirer",
    ]
    for link in links:
        assert link.origin == "https://dora.example.org"
        assert str(link.path) == "/auth/connexion"
        # paramètres de campagne Matomo, comme les autres notifications
        assert link.args["mtm_campaign"] == "MailsTransactionnels"
        assert link.args["mtm_kwd"] == "AuditContenus"
        # l'e-mail est commun à tous les destinataires : rien de personnel
        assert "login_hint" not in link.args
    assert "login_hint" not in body
    assert "Philibert" not in body
    assert "p@example.org" not in body


def test_review_link_goes_through_the_login_page(anomalies):
    link = furl(review_link(anomalies[0], "retirer"))

    assert link.args["next"] == "/audit/101?action=retirer"
    assert set(link.args) == {"next", "mtm_campaign", "mtm_kwd"}


def test_rendered_email_with_the_fake_check(fake_check, structure, anomalies, snapshot):
    send_anomalies_notification(
        fake_check, structure, anomalies, ["albert@example.org"]
    )

    assert mail.outbox[0].body == snapshot


def test_thematiques_email_follows_the_typography_rules(structure, anomalies):
    for anomaly in anomalies:
        anomaly.remove_url = review_link(anomaly, "retirer")
        anomaly.keep_url = review_link(anomaly, "conserver")

    # contexte attendu par le gabarit, documenté dans son en-tête
    markup = without_comments(
        render_to_string(
            "audit_content/thematiques-email.mjml",
            {
                "structure": structure,
                "services": [
                    {
                        "service": anomaly.service,
                        "anomalies": [
                            {
                                "anomaly": anomaly,
                                "category": "Mobilité",
                                "subcategories": ["Préparer un permis", "Financer"],
                            }
                        ],
                    }
                    for anomaly in anomalies
                ],
            },
        )
    )

    assert "Association Exemple" in markup
    assert "Atelier vélo" in markup
    # apostrophe courbe
    assert "'" not in markup
    assert "d’aider" in markup
    # espace fine insécable avant `:`, `;`, `!`, `?`
    assert "contribution&#8239;!" in markup
    assert "Qu’en pensez-vous&#8239;?" in markup
    assert not WRONG_SPACE.search(markup)
    # l'aperçu affiché par les messageries à la suite de l'objet
    assert "Certaines thématiques sélectionnées sur vos services" in markup
    # les thématiques en cause sont celles que la fiche porte déjà, pas des suggestions
    assert "certaines thématiques actuellement sélectionnées sur ces fiches" in markup
    assert (
        "Thématique actuellement sélectionnée sur cette fiche&#8239;: <strong>Mobilité</strong>"
        " (besoins&#8239;: Préparer un permis, Financer)"
    ) in markup
    assert "Elle ne correspond pas" in markup
    assert "Elle correspond bien" in markup
    # un lien par action et par anomalie ; `next` est encodé dans l'URL de connexion
    assert markup.count("action%3Dretirer") == 2
    assert markup.count("action%3Dconserver") == 2
    # l'introduction, les anomalies, puis la conclusion
    assert (
        markup.index("nous analysons régulièrement")
        < markup.index("Atelier vélo")
        < markup.index("Atelier code")
        < markup.index("Vous pouvez modifier vos informations")
    )


def test_review_links_are_set_on_the_anomalies_before_rendering(
    fake_check, structure, anomalies
):
    markup = render_notification_mjml(fake_check, structure, anomalies)

    assert anomalies[0].remove_url == review_link(anomalies[0], "retirer")
    assert anomalies[0].keep_url == review_link(anomalies[0], "conserver")
    assert "Retirer" in markup
