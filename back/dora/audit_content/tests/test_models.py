import pytest
from django.utils import timezone

from dora.audit_content.models import Anomaly

from .factories import make_anomaly


@pytest.mark.parametrize(
    ("reported", "resolved", "is_pending"),
    [
        (False, False, True),
        (True, False, False),
        (False, True, False),
        (True, True, False),
    ],
)
def test_anomaly_pending_queryset(reported, resolved, is_pending):
    now = timezone.now()
    anomaly = make_anomaly(
        reported_at=now if reported else None,
        resolution=Anomaly.Resolution.KEPT if resolved else None,
        resolved_at=now if resolved else None,
    )

    assert anomaly.is_pending is is_pending
    assert Anomaly.objects.pending().filter(pk=anomaly.pk).exists() is is_pending


def test_anomaly_last_seen_at_equals_detected_at_at_creation():
    anomaly = make_anomaly()

    anomaly.refresh_from_db()
    assert anomaly.detected_at is not None
    assert anomaly.last_seen_at == anomaly.detected_at
