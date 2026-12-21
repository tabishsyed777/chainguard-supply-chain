import { Background, Controls, MiniMap, ReactFlow, type Edge, type Node } from '@xyflow/react'
import type { Dashboard } from '../types'
import { Badge, Card } from '../ui'

const KIND_COLOR: Record<string, string> = {
  Supplier: '#1d4ed8', Port: '#0e7490', Part: '#7c3aed',
  Plant: '#be123c', Order: '#f59e0b', Country: '#374151',
}

export default function ImpactGraph({ data }: { data: Dashboard }) {
  const nodes: Node[] = data.graph.nodes.map((n) => ({
    id: n.id,
    position: n.position,
    data: { label: n.data.label },
    style: {
      background: KIND_COLOR[n.data.kind] ?? '#334155',
      color: '#fff',
      border: '1px solid rgba(255,255,255,0.25)',
      borderRadius: 10,
      padding: '8px 10px',
      fontSize: 11,
      width: 170,
    },
  }))
  const edges: Edge[] = data.graph.edges.map((e) => ({
    id: e.id, source: e.source, target: e.target, label: e.label,
    animated: e.label === 'ships_via',
    style: { stroke: '#475569' },
    labelStyle: { fill: '#94a3b8', fontSize: 9 },
  }))
  return (
    <div className="stack">
      <Card title="Impact graph" subtitle="Supplier → Port → Order → Part ← Plant (React Flow)"
        right={<div className="badges">{Object.keys(KIND_COLOR).map((k) => (
          <span key={k} className="legend-chip"><i style={{ background: KIND_COLOR[k] }} />{k}</span>
        ))}</div>}>
        <div className="graph-wrap">
          <ReactFlow nodes={nodes} edges={edges} fitView proOptions={{ hideAttribution: true }}>
            <Background color="#1e293b" gap={20} />
            <Controls />
            <MiniMap nodeColor={(n) => String(n.style?.background ?? '#334155')} maskColor="rgba(2,6,23,0.7)" />
          </ReactFlow>
        </div>
      </Card>
      <Card title="Traversal summary" subtitle="Named queries executed against the graph store">
        <div className="grid-3">
          <div className="stat"><span>Affected orders</span><strong>{data.impact?.affected_orders.length ?? 0}</strong></div>
          <div className="stat"><span>Plants at risk</span><strong>{data.impact?.plants_at_risk.length ?? 0}</strong></div>
          <div className="stat"><span>Graph nodes / edges</span><strong>{data.graph.nodes.length} / {data.graph.edges.length}</strong></div>
        </div>
        <div className="tags">
          {(data.signal?.ports ?? []).map((p) => <Badge key={p} tone="cyan">port:{p}</Badge>)}
          {(data.signal?.countries ?? []).map((c) => <Badge key={c} tone="violet">country:{c}</Badge>)}
        </div>
        {data.impact?.data_quality?.length ? (
          <ul className="quality">
            {data.impact.data_quality.map((q, i) => <li key={i}>{q}</li>)}
          </ul>
        ) : null}
        {data.impact?.assumptions?.length ? (
          <details>
            <summary>Model assumptions</summary>
            <ul>{data.impact.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
          </details>
        ) : null}
      </Card>
    </div>
  )
}
