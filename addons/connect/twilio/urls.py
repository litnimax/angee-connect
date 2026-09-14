"""Webhook routes mounted by the framework URL aggregator."""

from __future__ import annotations

from connect.twilio import views
from django.urls import path

urlpatterns = [
    path("twilio/voice/<str:account_sqid>", views.voice, name="twilio_voice"),
    path("twilio/domain/<str:account_sqid>", views.domain, name="twilio_domain"),
    path("twilio/app/<str:account_sqid>", views.app_voice, name="twilio_app"),
    path("twilio/status/<str:account_sqid>", views.status, name="twilio_status"),
    path(
        "twilio/dial-action/<str:account_sqid>/<str:voice_user_sqid>",
        views.dial_action,
        name="twilio_dial_action",
    ),
    path("twilio/gather/<str:callflow_sqid>", views.gather, name="twilio_gather"),
    path(
        "twilio/recording-status/<str:account_sqid>",
        views.recording_status,
        name="twilio_recording_status",
    ),
    path("twilio/vm-status/<str:account_sqid>", views.voicemail_status, name="twilio_vm_status"),
    path(
        "twilio/callerid-status/<str:account_sqid>",
        views.callerid_status,
        name="twilio_callerid_status",
    ),
    path("twilio/sms/<str:account_sqid>", views.sms, name="twilio_sms"),
    path("twilio/sms-status/<str:account_sqid>", views.sms_status, name="twilio_sms_status"),
]
