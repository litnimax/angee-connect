"""HTTP routes mounted by the framework URL aggregator."""

from __future__ import annotations

from connect.base import views
from django.urls import path

urlpatterns = [
    path("connect/recordings/<str:sqid>/audio", views.recording_audio, name="connect_recording_audio"),
]
