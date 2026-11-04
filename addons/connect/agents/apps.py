"""Optional call analysis integration; keep its label distinct from angee.agents."""

from django.apps import AppConfig


class ConnectAgentsConfig(AppConfig):
    name = "connect.agents"
    label = "connect_agents"
