"""
One simulation per visitor.

A public deployment must not let one visitor's Reset or failure change another visitor's screen. The browser
sends a random session id (query parameter `session`, or the `X-GridSentry-Session` header). Each id gets its
own saved state, so its own `simulation_id` in DynamoDB or its own JSON file locally. Requests with no id use
the shared default simulation, which is what the tests, curl and the API docs see.

Only the cheap, stateless parts are built per session. The topology, graph and Bedrock client are shared.
Evicting an idle session from memory loses nothing: its state is in storage and is rebuilt on its next request.
"""
import re
from collections import OrderedDict
from dataclasses import dataclass, replace
from threading import Lock

from fastapi import Request

from app.ai.context import ContextBuilder
from app.ai.service import AIService
from app.data.factory import build_state_repository
from app.services.dispatcher import DispatcherService
from app.services.simulation import Invalid, SimulationService
from app.settings import Settings

SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
HEADER = "x-gridsentry-session"
MAX_CACHED = 256


@dataclass(frozen=True)
class Workspace:
    simulation: SimulationService
    dispatcher: DispatcherService
    ai: AIService


class _SharedTopology:
    """A topology repository that hands back an already-loaded topology (no second read from storage)."""
    def __init__(self, topology):
        self.topology = topology

    def load(self):
        return self.topology


class Workspaces:
    def __init__(self, settings: Settings, default: Workspace):
        self.settings, self.default = settings, default
        self._cache: OrderedDict[str, Workspace] = OrderedDict()
        self._lock = Lock()

    def get(self, session: str | None) -> Workspace:
        if not session:
            return self.default
        if not SESSION_ID.match(session):
            raise Invalid("The session id must be 8 to 64 letters, digits, '-' or '_'.")
        with self._lock:
            found = self._cache.get(session)
            if found is not None:
                self._cache.move_to_end(session)
                return found
            built = self._build(session)
            self._cache[session] = built
            while len(self._cache) > MAX_CACHED:
                self._cache.popitem(last=False)
            return built

    def _build(self, session: str) -> Workspace:
        scoped = replace(self.settings, simulation_id=f"{self.settings.simulation_id}~{session}",
                         state_path=self.settings.state_path.with_name(f"{self.settings.state_path.stem}.{session}{self.settings.state_path.suffix}"))
        simulation = SimulationService(_SharedTopology(self.default.simulation.topology), build_state_repository(scoped, getattr(self.default.simulation.repo, "resource", None)))
        dispatcher = DispatcherService(simulation)
        ai = AIService(ContextBuilder(simulation, dispatcher), self.default.ai.model)
        return Workspace(simulation, dispatcher, ai)

    def for_request(self, request: Request) -> Workspace:
        return self.get(request.query_params.get("session") or request.headers.get(HEADER))
