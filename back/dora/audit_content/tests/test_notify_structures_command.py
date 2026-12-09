from datetime import UTC, datetime, timedelta

import pytest
from django.core import mail
from django.core.management import CommandError, call_command

from dora.audit_content import anomalies as store
from dora.audit_content import emails
from dora.audit_content.models import Anomaly
from dora.core.test_utils import make_structure, make_user
from dora.services.enums import ServiceStatus
from dora.services.models import Service
from dora.users.models import User

from .conftest import FakeCheck
from .factories import make_admin, make_anomaly, make_eligible_service

DETECTED = datetime(2026, 11, 2, 9, tzinfo=UTC)
# les services sont modifiés avant l'audit : leurs anomalies sont à jour
EDITED = DETECTED - timedelta(days=30)


class OtherCheck(FakeCheck):
    name = "other"
    email_subject = "Autre objet"


@pytest.fixture(autouse=True)
def production(settings):
    settings.ENVIRONMENT = "production"
    settings.FRONTEND_URL = "https://dora.example.org"
    settings.NO_REPLY_EMAIL = "ne-pas-repondre@example.org"


def make_notified_structure(*, name, admins=("admin",), detected_at=DETECTED, **kwargs):
    """Une structure avec ses admins joignables et une anomalie en attente à signaler."""
    structure = make_structure(name=name, **kwargs)
    for admin in admins:
        make_admin(structure, email=f"{admin}@{structure.slug}.example.org")
    make_pending_anomaly(structure, detected_at=detected_at)
    return structure


def make_pending_anomaly(structure, *, detected_at=DETECTED, **kwargs):
    service = make_eligible_service(
        structure, name=f"Atelier {FakeCheck.MARKER}", modification_date=EDITED
    )
    return make_anomaly(
        service=service,
        check_name=kwargs.pop("check_name", "fake"),
        key=FakeCheck.KEY,
        detected_at=detected_at,
        **kwargs,
    )


def anomalies_of(structure):
    return Anomaly.objects.filter(service__structure=structure)


def states():
    """Tout ce que la commande pourrait écrire."""
    return sorted(Anomaly.objects.values_list("pk", "reported_at", "recipients"))


def summary_of(caplog):
    return "\n".join(caplog.messages)


# Dry-run


def test_dry_run_sends_and_writes_nothing(fake_check, check_list, caplog):
    check_list.append(OtherCheck())
    first = make_notified_structure(name="Première", admins=("a", "b"))
    make_pending_anomaly(first)
    make_pending_anomaly(first, check_name="other")
    make_notified_structure(name="Seconde")
    before = states()

    call_command("notify_structures")

    assert mail.outbox == []
    assert states() == before
    summary = summary_of(caplog)
    assert "DRY-RUN" in summary
    # un e-mail par structure et par contrôle : deux pour la première
    assert "e-mails à envoyer : 3" in summary
    assert "destinataires : 5" in summary
    assert "anomalies du contrôle « fake » : 3" in summary
    assert "anomalies du contrôle « other » : 1" in summary


# Envoi


def test_wet_run_sends_one_email_per_structure_to_all_reachable_admins(fake_check):
    first = make_notified_structure(name="Première", admins=("zoe", "albert"))
    make_pending_anomaly(first)
    # ni un membre simple, ni un admin au compte inactif ou non validé
    make_user(structure=first, email="membre@example.org")
    make_admin(first, email="inactif@example.org", is_active=False)
    make_admin(first, email="invalide@example.org", is_valid=False)
    second = make_notified_structure(name="Seconde")

    call_command("notify_structures", "--wet-run")

    assert sorted(message.to for message in mail.outbox) == sorted(
        [
            [f"albert@{first.slug}.example.org", f"zoe@{first.slug}.example.org"],
            [f"admin@{second.slug}.example.org"],
        ]
    )
    # les destinataires sont enregistrés par identifiant : aucune adresse n'est
    # copiée sur l'anomalie, où elle survivrait à la suppression du compte
    admins = User.objects.filter(email__endswith=f"@{first.slug}.example.org")
    for anomaly in anomalies_of(first):
        assert anomaly.reported_at is not None
        assert anomaly.recipients == [
            admins.get(email__startswith="albert").pk,
            admins.get(email__startswith="zoe").pk,
        ]
    assert not Anomaly.objects.pending().exists()


def test_second_wet_run_sends_nothing(fake_check, caplog):
    make_notified_structure(name="Première")
    call_command("notify_structures", "--wet-run")
    mail.outbox.clear()
    before = states()

    call_command("notify_structures", "--wet-run")

    assert mail.outbox == []
    assert states() == before


# Anomalies laissées de côté


def test_anomaly_of_a_service_updated_since_is_not_sent_until_confirmed(
    fake_check, caplog
):
    structure = make_notified_structure(name="Première")
    stale = make_pending_anomaly(structure)
    Service.objects.filter(pk=stale.service_id).update(
        modification_date=DETECTED + timedelta(days=1)
    )

    call_command("notify_structures", "--wet-run")

    # l'autre anomalie de la structure part ; celle-ci reste en attente, intacte
    (message,) = mail.outbox
    stale.refresh_from_db()
    assert stale.is_pending
    assert stale.last_seen_at == DETECTED
    assert anomalies_of(structure).filter(reported_at__isnull=False).count() == 1
    assert "service modifié depuis la détection : 1" in summary_of(caplog)

    # un nouvel audit confirme l'anomalie : elle peut partir
    mail.outbox.clear()
    result = FakeCheck().run([stale.service], wet_run=True)
    store.refresh("fake", result, now=DETECTED + timedelta(days=2))

    call_command("notify_structures", "--wet-run")

    assert len(mail.outbox) == 1
    stale.refresh_from_db()
    assert stale.reported_at is not None


def test_anomaly_of_a_service_no_longer_exposed_is_not_sent(fake_check, caplog):
    structure = make_notified_structure(name="Première")
    unpublished = make_pending_anomaly(structure)
    Service.objects.filter(pk=unpublished.service_id).update(status=ServiceStatus.DRAFT)

    call_command("notify_structures", "--wet-run")

    assert len(mail.outbox) == 1
    unpublished.refresh_from_db()
    assert unpublished.is_pending
    assert "service qui n'est plus visible publiquement : 1" in summary_of(caplog)


def test_rules_of_a_check_are_not_checked_again_when_notifying(fake_check):
    # issu d'un modèle, une seule thématique : affaire du contrôle, pas de l'envoi
    structure = make_notified_structure(name="Première")
    single = make_pending_anomaly(structure)
    single.service.categories.set(single.service.categories.filter(value="mobilite"))

    call_command("notify_structures", "--wet-run")

    single.refresh_from_db()
    assert single.reported_at is not None


def test_structure_without_reachable_admin_gets_no_email(fake_check, caplog):
    structure = make_notified_structure(name="Première", admins=())
    make_user(structure=structure)
    make_admin(structure, is_active=False)
    before = states()

    call_command("notify_structures", "--wet-run")

    assert mail.outbox == []
    assert states() == before
    summary = summary_of(caplog)
    assert "structure sans administrateur joignable : 1" in summary
    assert "e-mails à envoyer : 0" in summary


def test_structure_with_only_stale_anomalies_gets_no_email(fake_check, caplog):
    stale_only = make_notified_structure(name="Première")
    Service.objects.filter(structure=stale_only).update(
        modification_date=DETECTED + timedelta(days=1)
    )
    other = make_notified_structure(name="Seconde")

    call_command("notify_structures", "--wet-run")

    assert [message.to for message in mail.outbox] == [
        [f"admin@{other.slug}.example.org"]
    ]
    assert anomalies_of(stale_only).get().is_pending
    assert "e-mails à envoyer : 1" in summary_of(caplog)


def test_resolved_anomalies_are_not_sent(fake_check):
    structure = make_notified_structure(name="Première")
    resolved = [
        make_pending_anomaly(structure, resolution=resolution, resolved_at=DETECTED)
        for resolution in Anomaly.Resolution
    ]

    call_command("notify_structures", "--wet-run")

    assert len(mail.outbox) == 1
    for anomaly in resolved:
        anomaly.refresh_from_db()
        assert anomaly.reported_at is None


def test_structure_with_only_resolved_anomalies_gets_no_email(fake_check):
    structure = make_structure()
    make_admin(structure)
    make_pending_anomaly(
        structure, resolution=Anomaly.Resolution.DISMISSED, resolved_at=DETECTED
    )

    call_command("notify_structures", "--wet-run")

    assert mail.outbox == []


# Options


def test_limit_caps_the_structures_emailed_oldest_pending_anomaly_first(fake_check):
    newest = make_notified_structure(
        name="Récente", detected_at=DETECTED + timedelta(days=2)
    )
    oldest = make_notified_structure(name="Ancienne", detected_at=DETECTED)
    middle = make_notified_structure(
        name="Moyenne", detected_at=DETECTED + timedelta(days=1)
    )
    # sans admin joignable : ne compte pas dans la limite
    make_notified_structure(
        name="Injoignable", admins=(), detected_at=DETECTED - timedelta(days=9)
    )

    def emailed():
        recipients = [message.to[0] for message in mail.outbox]
        mail.outbox.clear()
        return recipients

    call_command("notify_structures", "--wet-run", "--limit", "2")
    assert emailed() == [
        f"admin@{oldest.slug}.example.org",
        f"admin@{middle.slug}.example.org",
    ]

    # le lancement suivant atteint les structures suivantes
    call_command("notify_structures", "--wet-run", "--limit", "2")
    assert emailed() == [f"admin@{newest.slug}.example.org"]


def test_each_check_sends_its_own_email_for_its_own_anomalies(fake_check, check_list):
    other_check = OtherCheck()
    check_list.append(other_check)
    structure = make_notified_structure(name="Première")
    other = make_pending_anomaly(structure, check_name="other")
    only_other = make_structure(name="Seconde")
    make_admin(only_other)
    make_pending_anomaly(only_other, check_name="other")

    call_command("notify_structures", "--wet-run")

    # la première structure reçoit un e-mail par contrôle, la seconde un seul
    assert [message.subject for message in mail.outbox] == [
        "Objet factice",
        "Autre objet",
        "Autre objet",
    ]
    # l'anomalie de l'autre contrôle n'est que dans l'un de ses e-mails ;
    # `next` est encodé dans l'URL de connexion
    link = f"%2Faudit-content%2F{other.pk}&"
    assert [link in message.body for message in mail.outbox].count(True) == 1
    assert link not in mail.outbox[0].body
    assert not Anomaly.objects.pending().exists()


def test_anomalies_of_a_check_that_no_longer_exists_are_left_pending(fake_check):
    structure = make_notified_structure(name="Première")
    gone = make_pending_anomaly(structure, check_name="gone")

    call_command("notify_structures", "--wet-run")

    assert len(mail.outbox) == 1
    gone.refresh_from_db()
    assert gone.is_pending


def test_check_option_no_longer_exists(fake_check):
    make_notified_structure(name="Première")

    with pytest.raises(CommandError):
        call_command("notify_structures", "--wet-run", "--check", "fake")

    assert mail.outbox == []


def test_structure_option_restricts_the_run(fake_check):
    structure = make_notified_structure(name="Première")
    other = make_notified_structure(name="Seconde")

    call_command("notify_structures", "--wet-run", "--structure", structure.slug)

    assert [message.to for message in mail.outbox] == [
        [f"admin@{structure.slug}.example.org"]
    ]
    assert anomalies_of(other).get().is_pending


def test_structure_option_with_unknown_slug_is_refused(fake_check):
    with pytest.raises(CommandError) as excinfo:
        call_command("notify_structures", "--structure", "inconnue")

    assert "inconnue" in str(excinfo.value)


def test_to_option_redirects_every_email_and_leaves_anomalies_pending(fake_check):
    make_notified_structure(name="Première", admins=("a", "b"))
    make_notified_structure(name="Seconde")
    before = states()

    call_command(
        "notify_structures", "--wet-run", "--to", "test@example.org", "--limit", "5"
    )

    assert [message.to for message in mail.outbox] == [["test@example.org"]] * 2
    assert states() == before
    assert Anomaly.objects.pending().count() == 2


def test_to_option_without_limit_nor_structure_is_refused(fake_check):
    # un envoi de test ne doit pas déverser toutes les structures dans une boîte
    make_notified_structure(name="Première")

    with pytest.raises(CommandError) as excinfo:
        call_command("notify_structures", "--wet-run", "--to", "test@example.org")

    assert "--limit" in str(excinfo.value)
    assert "--structure" in str(excinfo.value)
    assert mail.outbox == []


def test_to_option_is_accepted_with_a_single_structure(fake_check):
    structure = make_notified_structure(name="Première")
    make_notified_structure(name="Seconde")

    call_command(
        "notify_structures",
        "--wet-run",
        "--to",
        "test@example.org",
        "--structure",
        structure.slug,
    )

    assert [message.to for message in mail.outbox] == [["test@example.org"]]


def test_to_option_without_wet_run_is_refused(fake_check):
    make_notified_structure(name="Première")

    with pytest.raises(CommandError) as excinfo:
        call_command("notify_structures", "--to", "test@example.org")

    assert "--wet-run" in str(excinfo.value)
    assert mail.outbox == []


def test_wet_run_without_to_is_refused_outside_production(fake_check, settings):
    settings.ENVIRONMENT = "staging"
    make_notified_structure(name="Première")
    before = states()

    with pytest.raises(CommandError) as excinfo:
        call_command("notify_structures", "--wet-run")

    assert "--to" in str(excinfo.value)
    assert mail.outbox == []
    assert states() == before


def test_wet_run_with_to_is_accepted_outside_production(fake_check, settings):
    settings.ENVIRONMENT = "staging"
    make_notified_structure(name="Première")

    call_command(
        "notify_structures", "--wet-run", "--to", "test@example.org", "--limit", "5"
    )

    assert [message.to for message in mail.outbox] == [["test@example.org"]]


def test_dry_run_is_accepted_outside_production(fake_check, settings):
    settings.ENVIRONMENT = "staging"
    make_notified_structure(name="Première")

    call_command("notify_structures")

    assert mail.outbox == []


# Erreurs


def test_sending_failure_on_one_structure_does_not_stop_the_others(
    fake_check, caplog, monkeypatch
):
    failing = make_notified_structure(name="Première", detected_at=DETECTED)
    sent = make_notified_structure(
        name="Seconde", detected_at=DETECTED + timedelta(days=1)
    )
    send = emails.send_anomalies_notification

    def flaky_send(check, structure, anomalies, recipients):
        if structure == failing:
            raise OSError("connexion SMTP refusée")
        return send(check, structure, anomalies, recipients)

    monkeypatch.setattr(emails, "send_anomalies_notification", flaky_send)

    call_command("notify_structures", "--wet-run")

    assert [message.to for message in mail.outbox] == [
        [f"admin@{sent.slug}.example.org"]
    ]
    assert anomalies_of(failing).get().is_pending
    assert not anomalies_of(sent).get().is_pending
    summary = summary_of(caplog)
    assert "connexion SMTP refusée" in caplog.text
    assert "e-mails envoyés : 1" in summary
    assert "envois en erreur : 1" in summary
