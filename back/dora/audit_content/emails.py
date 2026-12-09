from django.conf import settings
from django.template.loader import render_to_string
from furl import furl
from mjml import mjml2html

from dora.core.emails import send_mail

# Valeurs du paramètre `action` de la page de revue (voir le front, `/audit/[id]`).
ACTION_REMOVE = "retirer"
ACTION_KEEP = "conserver"


def review_link(anomaly, action: str) -> str:
    """Lien vers la page de revue d'une anomalie, en passant par la connexion.

    L'e-mail étant commun à tous les administrateurs de la structure, le lien
    n'a pas de `login_hint`.
    """
    review_page = furl(f"/audit/{anomaly.pk}").add({"action": action})
    link = furl(settings.FRONTEND_URL) / "auth" / "connexion"
    link.add(
        {
            "next": review_page.url,
            "mtm_campaign": "MailsTransactionnels",
            "mtm_kwd": "AuditContenus",
        }
    )
    return link.url


def render_notification_mjml(check, structure, anomalies) -> str:
    """Corps MJML de l'e-mail d'un contrôle à une structure, pour ces anomalies,
    toutes relevées par ce contrôle."""
    # Les liens sont construits ici, pas par le contrôle : son gabarit n'a que
    # les libellés des boutons à fournir.
    for anomaly in anomalies:
        anomaly.remove_url = review_link(anomaly, ACTION_REMOVE)
        anomaly.keep_url = review_link(anomaly, ACTION_KEEP)
    return render_to_string(
        check.email_template,
        check.email_context(anomalies) | {"structure": structure},
    )


def send_anomalies_notification(
    check, structure, anomalies, recipients: list[str]
) -> None:
    """Envoie à une structure l'e-mail d'un contrôle, qui lui signale les
    anomalies que ce contrôle y a relevées.

    Un seul message, dont tous les destinataires sont visibles (`to`) : chacun
    voit qui d'autre l'a reçu.
    """
    send_mail(
        check.email_subject,
        sorted(recipients),
        mjml2html(render_notification_mjml(check, structure, anomalies)),
        from_email=("La plateforme DORA", settings.NO_REPLY_EMAIL),
        # ignoré par `send_mail`, passé par cohérence avec les autres notifications
        tags=["notification"],
    )
