"""
Table definitions. The one place that says what the tables look like; the CloudFormation template
(template.yaml) mirrors it and a test fails if the two drift apart.

Access patterns
---------------
InfrastructureNodes         pk topology_id, sk node_id        all nodes of a topology (1 Query); node_id "#META" holds city + scenarios
InfrastructureDependencies  pk topology_id, sk edge_id        all edges (1 Query); edge_id = source#destination#type, so
                                                              begins_with("sub_a#") finds what a node feeds
                            GSI by-destination                what a node depends on: dest_key = topology_id#destination
RepairCrews                 pk topology_id, sk crew_id        all crews (1 Query)
SimulationHistory           pk simulation_id, sk rev (N)      latest state = Query newest-first, Limit 1. Every save adds a
                                                              snapshot; a conditional write on rev stops lost updates.
Incidents                   pk simulation_id#run, sk failed_at#node   one run's incidents in time order
                            GSI by-node                       one node's incidents across runs
DispatchAssignments         pk simulation_id#run, sk at#kind#crew#node  one run's dispatch decisions in time order
                            GSI by-crew                       one crew's decisions across runs
"""
from dataclasses import dataclass, field

S, N = "S", "N"


@dataclass(frozen=True)
class Index:
    name: str
    hash: tuple[str, str]
    range: tuple[str, str]


@dataclass(frozen=True)
class Table:
    hash: tuple[str, str]
    range: tuple[str, str]
    indexes: tuple[Index, ...] = field(default_factory=tuple)
    ttl: str | None = None


TABLES: dict[str, Table] = {
    "InfrastructureNodes": Table(("topology_id", S), ("node_id", S)),
    "InfrastructureDependencies": Table(("topology_id", S), ("edge_id", S),
                                        (Index("by-destination", ("dest_key", S), ("source_key", S)),)),
    "RepairCrews": Table(("topology_id", S), ("crew_id", S)),
    "SimulationHistory": Table(("simulation_id", S), ("rev", N), ttl="expires_at"),
    "Incidents": Table(("pk", S), ("sk", S), (Index("by-node", ("gsi1pk", S), ("gsi1sk", S)),)),
    "DispatchAssignments": Table(("pk", S), ("sk", S), (Index("by-crew", ("gsi1pk", S), ("gsi1sk", S)),)),
}
META_ID = "#META"


def create_tables(resource, prefix: str) -> list[str]:
    """Create any missing tables (for DynamoDB Local and tests). In AWS, template.yaml does this."""
    client, made = resource.meta.client, []
    existing = set(client.list_tables()["TableNames"])
    for logical, t in TABLES.items():
        name = prefix + logical
        if name in existing:
            continue
        attrs = {t.hash, t.range} | {a for i in t.indexes for a in (i.hash, i.range)}
        client.create_table(
            TableName=name, BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": ty} for n, ty in sorted(attrs)],
            KeySchema=[{"AttributeName": t.hash[0], "KeyType": "HASH"}, {"AttributeName": t.range[0], "KeyType": "RANGE"}],
            **({"GlobalSecondaryIndexes": [{
                "IndexName": i.name, "Projection": {"ProjectionType": "ALL"},
                "KeySchema": [{"AttributeName": i.hash[0], "KeyType": "HASH"}, {"AttributeName": i.range[0], "KeyType": "RANGE"}],
            } for i in t.indexes]} if t.indexes else {}))
        client.get_waiter("table_exists").wait(TableName=name)
        if t.ttl:
            client.update_time_to_live(TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": t.ttl})
        made.append(name)
    return made
