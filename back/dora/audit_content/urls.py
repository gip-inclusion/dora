from django.urls import path

from . import views

audit_content_patterns = [
    path(
        "audit/anomalies/<int:anomaly_id>/",
        views.anomaly_review,
        name="audit-anomaly-review",
    ),
]
