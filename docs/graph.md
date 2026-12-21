# Graph model and traversals

## Backend

`src/chainguard/graph/store.py` implements the graph on SQLite using recursive
CTEs. The `nodes` / `edges` schema and the recursive queries port directly to
Postgres (only the cycle guard differs: SQLite uses `instr`, Postgres uses
`position(... in ...)`). Neo4j users can load the same model with the Cypher in
this document. The seed used by the rest of the system is a SQLite file at
`data/generated/seed-<n>/graph.sqlite`.

## Nodes

| Label | Key | Properties |
|---|---|---|
| `Supplier` | `SUP-001` | country_code, port_id, lead_time_days, reliability, approved_vendor, tier, capacity_units, price_index |
| `Port` | `CNSHA` | country_code, lat, lon, congestion_index, turnaround_days |
| `Part` | `PART-001` | hs_code, category, base_unit_cost |
| `Plant` | `PLT-AUS` | city, state, daily_revenue, units_per_day, lat, lon, nearest_port |
| `Order` | `PO-10000` | supplier_id, part_id, plant_id, port_id, qty, value, due_date, eta_date, status, priority, unit_price |
| `Country` | `CN` | (label is the country name) |

`Country` is a documented extension; the five required node types are all
present.

## Edges

| From → To | Kind | Properties |
|---|---|---|
| Supplier → Part | `supplies` | rank, lead_time_days, unit_price_index, bilateral_import_value_usd (REAL Comtrade), hs_code, trade_period |
| Supplier → Order | `supplies` | — |
| Supplier → Port | `ships_via` | — |
| Order → Port | `ships_via` | leg=`gateway` for the US discharge port |
| Order → Part | `requires` | — |
| Plant → Part | `requires` | qty_per_unit, criticality, daily_usage |
| Order → Plant | `delivers_to` | — |
| Supplier/Port/Plant → Country | `located_in` | — |

## Named impact queries (SQL)

Orders routed through a port (origin **or** US gateway):

```sql
SELECT DISTINCT n.id, n.props
FROM edges e
JOIN nodes n ON n.id = e.src_id AND n.kind = 'Order'
WHERE e.kind = 'ships_via' AND e.dst_id IN ('USLAX', 'CNSHA');
```

Orders exposed to a supplier country:

```sql
SELECT DISTINCT o.id, o.props
FROM edges in_c
JOIN nodes c ON c.id = in_c.dst_id AND c.kind = 'Country'
JOIN nodes s ON s.id = in_c.src_id AND s.kind = 'Supplier'
JOIN edges sup ON sup.src_id = s.id AND sup.kind = 'supplies'
JOIN nodes o ON o.id = sup.dst_id AND o.kind = 'Order'
WHERE in_c.kind = 'located_in' AND c.id IN ('CN');
```

Recursive reachability with cycle protection:

```sql
WITH RECURSIVE reach(id, depth, path) AS (
    SELECT id, 0, '>' || id || '>' FROM nodes WHERE id IN ('CNSHA')
    UNION ALL
    SELECT e.dst_id, r.depth + 1, r.path || e.dst_id || '>'
    FROM reach r
    JOIN edges e ON e.src_id = r.id
    WHERE r.depth < 3
      AND instr(r.path, '>' || e.dst_id || '>') = 0
)
SELECT DISTINCT n.id, n.kind, n.label, n.props, reach.depth
FROM reach JOIN nodes n ON n.id = reach.id
ORDER BY reach.depth, n.id;
```

Downstream plant/part pairs that consume the parts on affected orders:

```sql
SELECT DISTINCT pl.id AS plant_id, pt.id AS part_id, req.props AS bom_props
FROM nodes o
JOIN edges op ON op.src_id = o.id AND op.kind = 'requires'
JOIN nodes pt ON pt.id = op.dst_id AND pt.kind = 'Part'
JOIN edges req ON req.dst_id = pt.id AND req.kind = 'requires'
JOIN nodes pl ON pl.id = req.src_id AND pl.kind = 'Plant'
WHERE o.id IN ('PO-10000', 'PO-10001');
```

Alternate suppliers for a part (country exclusion and vendor approval are
applied after the join):

```sql
SELECT s.id, s.label, s.props, e.props AS link_props
FROM edges e JOIN nodes s ON s.id = e.src_id
WHERE e.kind = 'supplies' AND e.dst_id = 'PART-001' AND s.kind = 'Supplier';
```

Indexes exist on `edges(src_id)`, `edges(dst_id)`, `edges(kind)` and
`nodes(kind)`.

## Neo4j / Cypher equivalent

```cypher
CREATE CONSTRAINT supplier_id IF NOT EXISTS FOR (s:Supplier) REQUIRE s.id IS UNIQUE;
CREATE CONSTRAINT port_id  IF NOT EXISTS FOR (p:Port)  REQUIRE p.id IS UNIQUE;
CREATE CONSTRAINT part_id  IF NOT EXISTS FOR (p:Part)  REQUIRE p.id IS UNIQUE;
CREATE CONSTRAINT plant_id IF NOT EXISTS FOR (p:Plant) REQUIRE p.id IS UNIQUE;
CREATE CONSTRAINT order_id IF NOT EXISTS FOR (o:Order) REQUIRE o.id IS UNIQUE;

// loading example
MERGE (s:Supplier {id: row.supplier_id})
MERGE (p:Part {id: row.part_id})
MERGE (s)-[:SUPPLIES {rank: row.rank, hs_code: row.hs_code,
                     bilateral_import_value_usd: row.trade_value}]->(p);
MERGE (o:Order {id: row.po_id})-[:SHIPS_VIA {leg: 'origin'}]->(:Port {id: row.port_id});
MERGE (o)-[:SHIPS_VIA {leg: 'gateway'}]->(:Port {id: row.gateway_port_id});
MERGE (pl:Plant {id: row.plant_id})-[:REQUIRES {qty_per_unit: row.qty,
                     daily_usage: row.daily_usage}]->(p);
```

Impact traversal:

```cypher
MATCH (o:Order)-[:SHIPS_VIA]->(p:Port)
WHERE p.id IN $ports AND o.status = 'open'
RETURN DISTINCT o

UNION

MATCH (c:Country)<-[:LOCATED_IN]-(:Supplier)-[:SUPPLIES]->(o:Order)
WHERE c.id IN $countries AND o.status = 'open'
RETURN DISTINCT o;
```

Downstream dependency (variable-length, cycle-safe in Neo4j via relationship
uniqueness):

```cypher
MATCH (o:Order)-[:REQUIRES]->(part:Part)<-[:REQUIRES]-(plant:Plant)
WHERE o.id IN $orders
RETURN DISTINCT plant, part;
```
