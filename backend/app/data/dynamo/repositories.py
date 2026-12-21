"""DynamoDB repositories. Business logic never imports this module; it only sees the interfaces."""
import logging
from datetime import datetime, timezone
from functools import wraps

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.data import logs
from app.data.dynamo.codec import from_item, to_item
from app.data.dynamo.schema import META_ID
from app.data.errors import StorageError, WriteConflict
from app.models import schemas as s
from app.settings import Settings

log = logging.getLogger("gridsentry.storage")
MAX_ITEM_BYTES = 380_000  # DynamoDB's limit is 400 KB per item


def dynamo_resource(settings: Settings):
    return boto3.resource(
        "dynamodb", region_name=settings.region, endpoint_url=settings.ddb_endpoint,
        config=Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=3, read_timeout=8))


_MESSAGES = {
    "ResourceNotFoundException": "A DynamoDB table was not found. Create the tables and load the topology first (see docs/DEPLOYMENT.md).",
    "AccessDeniedException": "AWS denied access to DynamoDB. Check the IAM role of the backend.",
    "UnrecognizedClientException": "AWS rejected the backend's credentials.",
    "ExpiredTokenException": "The backend's AWS credentials have expired.",
    "ProvisionedThroughputExceededException": "DynamoDB is throttling requests. Try again shortly.",
    "ThrottlingException": "DynamoDB is throttling requests. Try again shortly.",
    "RequestLimitExceeded": "DynamoDB is throttling requests. Try again shortly.",
    "ValidationException": "DynamoDB rejected the request.",
}


def guard(operation: str):
    """Turn boto3 errors into StorageError with a safe message. Details go to the log, never to the user."""
    def wrap(fn):
        @wraps(fn)
        def inner(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except StorageError:
                raise
            except ClientError as e:
                err = e.response.get("Error", {})
                log.error("dynamodb_error", extra={"ctx": {"operation": operation, "code": err.get("Code"), "detail": err.get("Message")}})
                raise StorageError(_MESSAGES.get(err.get("Code", ""), "DynamoDB is currently unavailable.")) from None
            except BotoCoreError as e:
                log.error("dynamodb_error", extra={"ctx": {"operation": operation, "code": type(e).__name__}})
                raise StorageError("The backend could not reach DynamoDB.") from None
        return inner
    return wrap


def _query_all(table, **kwargs) -> list[dict]:
    items = []
    while True:
        page = table.query(**kwargs)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


class DynamoTopologyRepository:
    """Nodes, dependencies and crews of one topology. Read-only for the API; written by `python -m app.deploy.seed`."""

    def __init__(self, settings: Settings, resource=None):
        resource = resource or dynamo_resource(settings)
        self.tid = settings.topology_id
        self.nodes = resource.Table(settings.table_prefix + "InfrastructureNodes")
        self.edges = resource.Table(settings.table_prefix + "InfrastructureDependencies")
        self.crews = resource.Table(settings.table_prefix + "RepairCrews")

    @guard("load_topology")
    def load(self) -> s.Topology:
        key = Key("topology_id").eq(self.tid)
        node_rows = [from_item(i) for i in _query_all(self.nodes, KeyConditionExpression=key, ConsistentRead=True)]
        meta = next((i for i in node_rows if i["node_id"] == META_ID), None)
        node_rows = [i for i in node_rows if i["node_id"] != META_ID]
        if meta is None or not node_rows:
            raise StorageError(f"No topology '{self.tid}' found in DynamoDB. Load it with: python -m app.deploy.seed")
        edge_rows = [from_item(i) for i in _query_all(self.edges, KeyConditionExpression=key, ConsistentRead=True)]
        crew_rows = [from_item(i) for i in _query_all(self.crews, KeyConditionExpression=key, ConsistentRead=True)]
        strip = {"topology_id", "node_id", "edge_id", "crew_id", "dest_key", "source_key", "seq"}
        ordered = lambda rows: [{k: v for k, v in r.items() if k not in strip} for r in sorted(rows, key=lambda r: r["seq"])]
        return s.Topology(city=meta["city"], scenarios=meta["scenarios"], nodes=ordered(node_rows),
                          edges=ordered(edge_rows), crews=ordered(crew_rows))

    @guard("edges_into")
    def edges_into(self, node_id: str) -> list[s.Dependency]:
        """What a node depends on, via the by-destination index."""
        rows = _query_all(self.edges, IndexName="by-destination", KeyConditionExpression=Key("dest_key").eq(f"{self.tid}#{node_id}"))
        return [s.Dependency(**{k: v for k, v in from_item(r).items() if k in s.Dependency.model_fields}) for r in rows]


class DynamoStateRepository:
    """
    The simulation record, stored as one snapshot per revision in SimulationHistory.

    Reading the latest state is one consistent Query. Writing is one conditional put that fails if
    another writer already used that revision, so two Lambda instances cannot silently overwrite each
    other. Incidents and DispatchAssignments are projections written after the snapshot is committed:
    if that second step fails, the state is still saved and the next save repairs the projection.
    """

    def __init__(self, settings: Settings, resource=None):
        resource = resource or dynamo_resource(settings)
        self.resource = resource   # shared with per-visitor workspaces, so a new visitor does not build a new client
        p = settings.table_prefix
        self.sim, self.ttl_days = settings.simulation_id, settings.history_ttl_days
        self.history = resource.Table(p + "SimulationHistory")
        self.incidents = resource.Table(p + "Incidents")
        self.assignments = resource.Table(p + "DispatchAssignments")

    # ------------------------------------------------------------ reads

    def _latest(self, attribute: str | None = None) -> dict | None:
        """The newest snapshot (strongly consistent), or just one attribute of it."""
        kwargs = dict(KeyConditionExpression=Key("simulation_id").eq(self.sim), ScanIndexForward=False, Limit=1, ConsistentRead=True)
        if attribute:
            kwargs.update(ProjectionExpression="#a", ExpressionAttributeNames={"#a": attribute})
        items = self.history.query(**kwargs)["Items"]
        return from_item(items[0]) if items else None

    @guard("load_state")
    def load(self) -> s.SimulationRecord:
        row = self._latest()
        return s.SimulationRecord.model_validate_json(row["record_json"]) if row else s.SimulationRecord()

    @guard("revision")
    def revision(self) -> int:
        row = self._latest("rev")
        return row["rev"] if row else 0

    @guard("versions")
    def versions(self, limit: int = 20) -> list[s.VersionInfo]:
        rows = self.history.query(
            KeyConditionExpression=Key("simulation_id").eq(self.sim), ScanIndexForward=False, Limit=limit,
            ProjectionExpression="#rev, saved_at, #run, scenario_id, failures, assignments",
            ExpressionAttributeNames={"#rev": "rev", "#run": "run"})["Items"]
        return [s.VersionInfo(**from_item(r)) for r in rows]

    def _current_run(self) -> int:
        row = self._latest("run")
        return row["run"] if row else 1

    @guard("incident_log")
    def incident_log(self, node_id: str | None = None, run: int | None = None) -> list[s.IncidentLogItem]:
        if node_id:
            rows = _query_all(self.incidents, IndexName="by-node", KeyConditionExpression=Key("gsi1pk").eq(f"{self.sim}#{node_id}"))
            rows = [r for r in rows if run is None or r["run"] == run]
        else:
            rows = _query_all(self.incidents, KeyConditionExpression=Key("pk").eq(self._pk(run or self._current_run())))
        fields = s.IncidentLogItem.model_fields
        return [s.IncidentLogItem(**{k: v for k, v in from_item(r).items() if k in fields}) for r in rows]

    @guard("assignment_log")
    def assignment_log(self, crew_id: str | None = None, run: int | None = None) -> list[s.AssignmentLogItem]:
        if crew_id:
            rows = _query_all(self.assignments, IndexName="by-crew", KeyConditionExpression=Key("gsi1pk").eq(f"{self.sim}#{crew_id}"))
            rows = [r for r in rows if run is None or r["run"] == run]
        else:
            rows = _query_all(self.assignments, KeyConditionExpression=Key("pk").eq(self._pk(run or self._current_run())))
        fields = s.AssignmentLogItem.model_fields
        return [s.AssignmentLogItem(**{k: v for k, v in from_item(r).items() if k in fields}) for r in rows]

    # ------------------------------------------------------------ writes

    @guard("save_state")
    def save(self, record: s.SimulationRecord) -> None:
        record.rev += 1
        payload = record.model_dump_json()
        if len(payload.encode()) > MAX_ITEM_BYTES:
            record.rev -= 1
            raise StorageError("The simulation state is too large to save. Reset the simulation.")
        now = datetime.now(timezone.utc)
        item = {"simulation_id": self.sim, "rev": record.rev, "saved_at": now.isoformat(timespec="seconds"), "run": record.run,
                "scenario_id": record.scenario_id, "failures": len(record.failures), "assignments": len(record.assignments),
                "record_json": payload}
        if self.ttl_days:
            item["expires_at"] = int(now.timestamp()) + self.ttl_days * 86400
        try:
            self.history.put_item(Item=to_item(item), ConditionExpression="attribute_not_exists(rev)")
        except ClientError as e:
            record.rev -= 1
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise WriteConflict("The simulation was changed by someone else at the same moment. Reload and try again.") from None
            raise
        except BaseException:
            record.rev -= 1
            raise
        try:
            self._project(record)
        except StorageError:
            log.error("projection_failed", extra={"ctx": {"rev": record.rev}})  # state is saved; the next save repairs it

    def _pk(self, run: int) -> str:
        return f"{self.sim}#run{run:06d}"

    @guard("project")
    def _project(self, record: s.SimulationRecord) -> None:
        incident_rows = {}
        for i in logs.incident_items(record, archived_runs={record.run - 1}):
            incident_rows[(i["run"], logs.incident_key(i))] = {
                "pk": self._pk(i["run"]), "sk": logs.incident_key(i), "gsi1pk": f"{self.sim}#{i['node_id']}",
                "gsi1sk": f"{i['run']:06d}#{i['failed_at']:04d}", **i}
        assignment_rows = {}
        for a in logs.assignment_items(record):
            assignment_rows[logs.assignment_key(a)] = {
                "pk": self._pk(a["run"]), "sk": logs.assignment_key(a), "gsi1pk": f"{self.sim}#{a['crew_id']}",
                "gsi1sk": f"{a['run']:06d}#{a['at']:04d}#{a['kind']}", **a}
        self._sync(self.incidents, self._pk(record.run), [r for (run, _), r in incident_rows.items()])
        self._sync(self.assignments, self._pk(record.run), list(assignment_rows.values()))

    @staticmethod
    def _sync(table, current_pk: str, rows: list[dict]) -> None:
        """Write the rows, and remove rows of the current run that the record no longer contains."""
        wanted = {r["sk"] for r in rows if r["pk"] == current_pk}
        stale = [i["sk"] for i in _query_all(table, KeyConditionExpression=Key("pk").eq(current_pk), ProjectionExpression="sk")
                 if i["sk"] not in wanted]
        with table.batch_writer() as batch:
            for r in rows:
                batch.put_item(Item=to_item(r))
            for sk in stale:
                batch.delete_item(Key={"pk": current_pk, "sk": sk})
