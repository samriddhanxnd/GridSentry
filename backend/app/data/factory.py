"""The only place that decides which storage backend runs."""
from app.data.repository import JsonStateRepository, JsonTopologyRepository, StateRepository, TopologyRepository
from app.settings import Settings


def build_repositories(settings: Settings) -> tuple[TopologyRepository, StateRepository]:
    if settings.storage == "local":
        return JsonTopologyRepository(), JsonStateRepository(settings.state_path)
    from app.data.dynamo.repositories import DynamoStateRepository, DynamoTopologyRepository, dynamo_resource
    resource = dynamo_resource(settings)
    return DynamoTopologyRepository(settings, resource), DynamoStateRepository(settings, resource)


def build_state_repository(settings: Settings, resource=None) -> StateRepository:
    """Just the state repository. Used for per-visitor workspaces, which share the already-loaded topology."""
    if settings.storage == "local":
        return JsonStateRepository(settings.state_path)
    from app.data.dynamo.repositories import DynamoStateRepository
    return DynamoStateRepository(settings, resource)
