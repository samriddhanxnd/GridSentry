"""Storage interfaces. A DynamoDB implementation only needs to satisfy these."""
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from app.data import logs
from app.models.schemas import (AssignmentLogItem, IncidentLogItem, SimulationRecord, Topology, VersionInfo)


class TopologyRepository(Protocol):
    def load(self) -> Topology: ...


class StateRepository(Protocol):
    """
    Persists the simulation record. Implementations: JsonStateRepository (local, no AWS) and
    DynamoStateRepository. Business logic only ever uses these methods.

    save() raises WriteConflict if the stored state changed since it was loaded, and StorageError
    (with a message that is safe to show) for any other storage failure.
    """
    def load(self) -> SimulationRecord: ...
    def save(self, record: SimulationRecord) -> None: ...
    def revision(self) -> int: ...
    def versions(self, limit: int = 20) -> list[VersionInfo]: ...
    def incident_log(self, node_id: str | None = None, run: int | None = None) -> list[IncidentLogItem]: ...
    def assignment_log(self, crew_id: str | None = None, run: int | None = None) -> list[AssignmentLogItem]: ...


class JsonTopologyRepository:
    def __init__(self, path: Path = Path(__file__).with_name("seed.json")):
        self.path = path

    def load(self) -> Topology:
        return Topology.model_validate_json(self.path.read_text(encoding="utf-8"))


class JsonStateRepository:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> SimulationRecord:
        if not self.path.exists():
            return SimulationRecord()
        return SimulationRecord.model_validate_json(self.path.read_text(encoding="utf-8"))

    def save(self, record: SimulationRecord) -> None:
        record.rev += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(record.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, self.path)  # atomic

    # -- read side. A JSON file keeps only the current state, so there is one version and the log
    #    covers the current run plus whatever the record archived.

    def revision(self) -> int:
        return self.load().rev

    def versions(self, limit: int = 20) -> list[VersionInfo]:
        r = self.load()
        saved = datetime.fromtimestamp(self.path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds") if self.path.exists() else None
        return [VersionInfo(rev=r.rev, run=r.run, saved_at=saved, scenario_id=r.scenario_id,
                            failures=len(r.failures), assignments=len(r.assignments))][:limit]

    def incident_log(self, node_id: str | None = None, run: int | None = None) -> list[IncidentLogItem]:
        r = self.load()
        rows = [i for i in logs.incident_items(r) if (node_id is None or i["node_id"] == node_id)
                and (run is None or i["run"] == run) and (node_id is not None or run is not None or i["run"] == r.run)]
        rows.sort(key=lambda i: (i["run"], i["failed_at"], i["node_id"]))
        return [IncidentLogItem(**i) for i in rows]

    def assignment_log(self, crew_id: str | None = None, run: int | None = None) -> list[AssignmentLogItem]:
        r = self.load()
        rows = [a for a in logs.assignment_items(r) if (crew_id is None or a["crew_id"] == crew_id) and (run is None or a["run"] == run)]
        rows.sort(key=lambda a: (a["run"], logs.assignment_key(a)))
        return [AssignmentLogItem(**a) for a in rows]
