from django.urls import path

from . import views

audit_content_patterns = [
    path(
        "audit-content/anomalies/<int:anomaly_id>/",
        views.anomaly_review,
        name="audit-content-anomaly-review",
    ),
]
