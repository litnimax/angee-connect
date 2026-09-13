"""HTTP routes mounted by the framework URL aggregator."""

from __future__ import annotations

from django.urls import path

from connect.base import views

urlpatterns = [
    path("connect/recordings/<str:sqid>/audio", views.recording_audio, name="connect_recording_audio"),
]
