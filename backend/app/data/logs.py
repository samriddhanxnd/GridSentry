"""
Incident and dispatch-decision log rows, derived from a SimulationRecord.

Both storage backends build their log rows with this code, so the audit endpoints return the same
answer whether the data sits in a JSON file or in DynamoDB.
"""
from app.models import schemas as s


def incident_key(i: dict) -> str:
    return f"{i['failed_at']:04d}#{i['node_id']}"


def incident_items(record: s.SimulationRecord, *, archived_runs: set[int] | None = None) -> list[dict]:
    """The current run's failures, plus archived entries (all of them, or only the listed runs)."""
    out = [dict(run=record.run, node_id=f.node_id, failed_at=f.failed_at, resolved_at=f.restored_at,
                status="active" if f.restored_at is None else "restored", severity=None, total_affected=None)
           for f in record.failures]
    out += [dict(run=e.run, node_id=e.node_id, failed_at=e.failed_at, resolved_at=e.resolved_at, status=e.status,
                 severity=e.severity.value, total_affected=e.total_affected)
            for e in record.archive if archived_runs is None or e.run in archived_runs]
    return out


def assignment_key(a: dict) -> str:
    return f"{a['at']:04d}#{'ASSIGN' if a['kind'] == 'assign' else 'AVAIL'}#{a['crew_id']}#{a['node_id'] or ''}"


def assignment_items(record: s.SimulationRecord) -> list[dict]:
    """Operator decisions: crews sent to repairs, and crews marked on or off duty."""
    out = [dict(run=record.run, kind="assign", at=a.at, crew_id=a.crew_id, node_id=a.node_id, available=None)
           for a in record.assignments]
    out += [dict(run=record.run, kind="availability", at=c.at, crew_id=c.crew_id, node_id=None, available=c.available)
            for c in record.availability]
    return out
