from datetime import UTC, datetime, timedelta

import pytest
from django.core import mail
from django.core.management import CommandError, call_command
from freezegun import freeze_time

from dora.audit_content.models import Anomaly
from dora.core.test_utils import make_model, make_published_service
from dora.services.models import Service

from .conftest import FakeCheck
from .factories import make_anomaly, make_audited_structure, make_eligible_service

OLDER = datetime(2026, 10, 1, tzinfo=UTC)
NEWER = datetime(2026, 11, 20, tzinfo=UTC)


class OtherCheck(FakeCheck):
    name = "other"


def make_flagged_service(structure, **kwargs):
    return make_eligible_service(
        structure, name=f"Atelier {FakeCheck.MARKER}", **kwargs
    )


def test_dry_run_calls_the_check_and_writes_nothing(fake_check, caplog):
    structure = make_audited_structure()
    make_flagged_service(structure)
    make_eligible_service(structure, model=make_model(structure=structure))
    make_published_service(structure=structure, categories="mobilite")

    call_command("audit")

    assert len(fake_check.calls) == 1
    assert fake_check.calls[0]["wet_run"] is False
    # tous les services visibles publiquement : chaque contrôle fait son tri
    assert len(fake_check.calls[0]["services"]) == 4
    assert not Anomaly.objects.exists()

    summary = "\n".join(caplog.messages)
    assert "DRY-RUN" in summary
    assert "structures retenues : 1" in summary
    assert "services visibles publiquement : 4" in summary
    assert "ignorés" not in summary
    # les lignes du contrôle
    assert "contrôle « fake »" in summary
    assert "services évalués : 4" in summary
    assert "anomalies relevées : 1" in summary
    assert "anomalies en attente : 0, structures concernées : 0" in summary


def test_wet_run_stores_anomalies(fake_check, caplog):
    structure = make_audited_structure()
    flagged = make_flagged_service(structure)

    call_command("audit", "--wet-run")

    anomaly = Anomaly.objects.get()
    assert (anomaly.check_name, anomaly.service, anomaly.key) == (
        "fake",
        flagged,
        "marker",
    )
    assert fake_check.calls[0]["wet_run"] is True

    summary = "\n".join(caplog.messages)
    assert "PRODUCTION RUN" in summary
    assert "anomalies créées : 1, confirmées : 0, supprimées : 0" in summary
    assert "anomalies en attente : 1, structures concernées : 1" in summary


def test_second_wet_run_creates_nothing_and_moves_last_seen_at(fake_check):
    make_flagged_service(make_audited_structure())

    with freeze_time(OLDER):
        call_command("audit", "--wet-run")
    with freeze_time(NEWER):
        call_command("audit", "--wet-run")

    anomaly = Anomaly.objects.get()
    assert anomaly.detected_at == OLDER
    assert anomaly.last_seen_at == NEWER


def test_anomaly_is_dated_from_the_start_of_the_audit(
    check_list, fake_templates, settings
):
    settings.ENVIRONMENT = "production"
    service = make_flagged_service(make_audited_structure(), modification_date=OLDER)
    started_at = datetime(2026, 11, 2, 9, tzinfo=UTC)

    class SlowCheck(FakeCheck):
        """Un contrôle qui dure : le service est modifié pendant qu'il tourne."""

        def run(self, services, *, wet_run):
            result = super().run(services, wet_run=wet_run)
            frozen.move_to(started_at + timedelta(hours=2))
            Service.objects.filter(pk=service.pk).update(
                modification_date=started_at + timedelta(hours=1)
            )
            return result

    check_list.append(SlowCheck())

    with freeze_time(started_at) as frozen:
        call_command("audit", "--wet-run")
        call_command("notify_structures", "--wet-run")

    # L'anomalie porte sur le service tel qu'il était au début de l'audit : une
    # modification faite depuis la rend peut-être caduque, elle n'est pas envoyée.
    anomaly = Anomaly.objects.get()
    assert anomaly.detected_at == started_at
    assert anomaly.last_seen_at == started_at
    assert anomaly.reported_at is None
    assert mail.outbox == []


def test_every_check_runs_in_the_order_of_the_list(fake_check, check_list, caplog):
    other = OtherCheck()
    check_list.append(other)
    make_flagged_service(make_audited_structure())

    call_command("audit", "--wet-run")

    assert len(fake_check.calls) == len(other.calls) == 1
    assert sorted(f.check_name for f in Anomaly.objects.all()) == ["fake", "other"]
    summary = "\n".join(caplog.messages)
    assert summary.index("contrôle « fake »") < summary.index("contrôle « other »")


@pytest.mark.parametrize("option", ["--check", "--model"])
def test_removed_options_are_refused(fake_check, option):
    with pytest.raises(CommandError):
        call_command("audit", option, "valeur")

    assert fake_check.calls == []


def test_limit_reaches_the_selection(fake_check):
    make_audited_structure(edited_at=OLDER)
    # la plus récemment modifiée est classée première
    first = make_audited_structure(edited_at=NEWER)

    call_command("audit", "--limit", "1")

    services = fake_check.calls[0]["services"]
    assert {service.structure_id for service in services} == {first.id}


def test_structure_option_restricts_the_run(fake_check):
    audited = make_audited_structure(edited_at=OLDER)
    flagged = make_flagged_service(audited)
    # plus récente : la limite la retiendrait à la place de l'autre
    other = make_audited_structure(edited_at=NEWER)
    other_service = make_flagged_service(other)
    # anomalie en attente d'une autre structure, que le contrôle ne relèverait plus
    untouched = make_anomaly(
        service=make_eligible_service(other), check_name="fake", key="marker"
    )

    call_command("audit", "--wet-run", "--structure", audited.slug, "--limit", "0")

    services = fake_check.calls[0]["services"]
    assert {service.structure_id for service in services} == {audited.id}
    assert set(Anomaly.objects.values_list("service_id", flat=True)) == {
        flagged.id,
        untouched.service_id,
    }
    assert not Anomaly.objects.filter(service=other_service).exists()


def test_structure_option_reports_the_exclusion(fake_check):
    structure = make_audited_structure(is_obsolete=True)

    with pytest.raises(CommandError) as excinfo:
        call_command("audit", "--structure", structure.slug)

    assert "structure obsolète" in str(excinfo.value)
    assert fake_check.calls == []


def test_structure_option_with_unknown_slug_is_refused(fake_check):
    with pytest.raises(CommandError) as excinfo:
        call_command("audit", "--structure", "inconnue")

    assert "inconnue" in str(excinfo.value)
