"""
Load the topology (nodes, dependencies, crews, scenarios) into DynamoDB.

    python -m app.deploy.seed                       # tables must already exist (created by template.yaml)
    python -m app.deploy.seed --create-tables       # DynamoDB Local / first run outside CloudFormation
    python -m app.deploy.seed --file my-city.json   # another topology file

Safe to run again: it upserts, and removes rows of this topology that are no longer in the file.
Configuration comes from the same SAMARIUM_* environment variables as the API.
"""
import argparse
import sys
from pathlib import Path

from app.data.dynamo.codec import to_item
from app.data.dynamo.repositories import _query_all, dynamo_resource
from app.data.dynamo.schema import META_ID, create_tables
from app.data.errors import StorageError
from app.data.repository import JsonTopologyRepository
from app.models import schemas as s
from app.settings import ConfigError, Settings
from boto3.dynamodb.conditions import Key


def topology_rows(tid: str, topo: s.Topology) -> dict[str, list[dict]]:
    ids = {n.id for n in topo.nodes}
    if len(ids) != len(topo.nodes) or len({c.id for c in topo.crews}) != len(topo.crews):
        raise ValueError("Duplicate node or crew ids in the topology file")
    edge_ids = [f"{e.source}#{e.destination}#{e.dependency_type}" for e in topo.edges]
    if len(set(edge_ids)) != len(edge_ids):
        raise ValueError("Two dependencies share the same source, destination and type")
    for e in topo.edges:
        if e.source not in ids or e.destination not in ids:
            raise ValueError(f"Dependency {e.source} -> {e.destination} refers to an unknown node")
    return {
        "InfrastructureNodes": [{"topology_id": tid, "node_id": META_ID, "seq": -1, "city": topo.city,
                                 "scenarios": [x.model_dump() for x in topo.scenarios]}]
                               + [{"topology_id": tid, "node_id": n.id, "seq": i, **n.model_dump(mode="json")} for i, n in enumerate(topo.nodes)],
        "InfrastructureDependencies": [{"topology_id": tid, "edge_id": eid, "dest_key": f"{tid}#{e.destination}",
                                        "source_key": f"{e.source}#{e.dependency_type}", "seq": i, **e.model_dump(mode="json")}
                                       for i, (eid, e) in enumerate(zip(edge_ids, topo.edges))],
        "RepairCrews": [{"topology_id": tid, "crew_id": c.id, "seq": i, **c.model_dump(mode="json")} for i, c in enumerate(topo.crews)],
    }


def seed(resource, settings: Settings, topo: s.Topology, prune: bool = True) -> dict[str, int]:
    sort_key = {"InfrastructureNodes": "node_id", "InfrastructureDependencies": "edge_id", "RepairCrews": "crew_id"}
    counts = {}
    for logical, rows in topology_rows(settings.topology_id, topo).items():
        table = resource.Table(settings.table_prefix + logical)
        key = sort_key[logical]
        existing = {r[key] for r in _query_all(table, KeyConditionExpression=Key("topology_id").eq(settings.topology_id), ProjectionExpression=key if key != "node_id" else "node_id")}
        keep = {r[key] for r in rows}
        with table.batch_writer() as batch:
            for r in rows:
                batch.put_item(Item=to_item(r))
            if prune:
                for gone in existing - keep:
                    batch.delete_item(Key={"topology_id": settings.topology_id, key: gone})
        counts[logical] = len(rows)
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", type=Path, help="topology JSON (default: the built-in Port Meridian data)")
    ap.add_argument("--create-tables", action="store_true", help="create the six tables first if they do not exist")
    ap.add_argument("--no-prune", action="store_true", help="do not delete rows missing from the file")
    args = ap.parse_args(argv)
    try:
        settings = Settings.from_env()
        topo = JsonTopologyRepository(args.file).load() if args.file else JsonTopologyRepository().load()
        resource = dynamo_resource(settings)
        if args.create_tables:
            print("Created tables:", ", ".join(create_tables(resource, settings.table_prefix)) or "none (already exist)")
        for table, n in seed(resource, settings, topo, prune=not args.no_prune).items():
            print(f"{settings.table_prefix}{table}: {n} rows")
    except (ConfigError, ValueError, StorageError) as e:
        print("Error:", e, file=sys.stderr)
        return 1
    except Exception as e:  # boto3 errors: show the type, never dump credentials or request data
        print(f"Error: {type(e).__name__}. Check your AWS credentials, region and table names.", file=sys.stderr)
        return 1
    print(f"Topology '{settings.topology_id}' loaded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
