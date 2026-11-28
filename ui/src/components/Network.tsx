// The person network from `relations`: who approves whose postings, who creates, posts or pays
// which vendor or customer. Drawn as two columns (acting user on the left; users, vendors and
// customers acted on to the right), so a user acting on the own user ID shows as a straight,
// heavier line between two nodes of the same name. The table below lists every relation.

import { useMemo, useState, type KeyboardEvent } from "react";
import { useApp } from "../app-context";
import { STATUS_LABEL, humanize, plural } from "../lib/format";
import { personOfUser } from "../lib/model";
import { linksOfPerson } from "../lib/view";
import type { Relation, RelationTargetType } from "../types";
import { SourceCite } from "./bits";

const W = 760;
const ROW = 38;
const HEADER = 26;
const LEFT_X = 262;
const RIGHT_X = 498;
const TOP = 30;
const LABEL_ALL_EDGES_UP_TO = 10;
const LABEL_GAP = 17;

/** Moves labels that would sit on top of each other apart, keeping their vertical order. */
function spread(labels: { key: string; y: number }[]): Map<string, number> {
  const sorted = [...labels].sort((a, b) => a.y - b.y);
  const out = new Map<string, number>();
  let previous = Number.NEGATIVE_INFINITY;
  for (const label of sorted) {
    const y = Math.max(label.y, previous + LABEL_GAP);
    out.set(label.key, y);
    previous = y;
  }
  return out;
}

const TYPE_LABEL: Record<RelationTargetType, string> = { user: "Users", vendor: "Vendors", customer: "Customers" };
const TYPE_COLOR: Record<RelationTargetType, string> = {
  user: "var(--series-1)",
  vendor: "var(--series-2)",
  customer: "var(--series-3)",
};

function NodeShape({ type, r = 6 }: { type: RelationTargetType; r?: number }) {
  const fill = TYPE_COLOR[type];
  if (type === "user") return <circle r={r} fill={fill} />;
  if (type === "vendor") return <rect x={-r} y={-r} width={2 * r} height={2 * r} rx={1.5} fill={fill} />;
  return <path d={`M 0 ${-r * 1.25} L ${r * 1.25} 0 L 0 ${r * 1.25} L ${-r * 1.25} 0 Z`} fill={fill} />;
}

interface Edge {
  key: string;
  from: string;
  to_type: RelationTargetType;
  to_id: string;
  relations: Relation[];
  total: number;
  self: boolean;
}

const leftKey = (userId: string) => `L\u0000${userId}`;
const rightKey = (type: RelationTargetType, id: string) => `R\u0000${type}\u0000${id}`;

export function Network() {
  const { view, openPerson, openRelation } = useApp();
  const [active, setActive] = useState<string | null>(null);
  const { relations } = view.run;

  const layout = useMemo(() => {
    const edges = new Map<string, Edge>();
    const left: string[] = [];
    const right: Record<RelationTargetType, string[]> = { user: [], vendor: [], customer: [] };
    for (const r of relations) {
      if (!left.includes(r.from_user_id)) left.push(r.from_user_id);
      const group = right[r.to_type] ?? (right[r.to_type] = []);
      if (!group.includes(r.to_id)) group.push(r.to_id);
      const key = JSON.stringify([r.from_user_id, r.to_type, r.to_id]);
      const edge = edges.get(key);
      if (edge) {
        edge.relations.push(r);
        edge.total += r.count;
      } else {
        edges.set(key, {
          key,
          from: r.from_user_id,
          to_type: r.to_type,
          to_id: r.to_id,
          relations: [r],
          total: r.count,
          self: r.to_type === "user" && r.to_id === r.from_user_id,
        });
      }
    }
    const leftY = new Map<string, number>();
    left.forEach((id, i) => leftY.set(id, TOP + HEADER + i * ROW + ROW / 2));
    const rightY = new Map<string, number>();
    const headers: { type: RelationTargetType; y: number }[] = [];
    let y = TOP;
    for (const type of ["user", "vendor", "customer"] as const) {
      if (right[type].length === 0) continue;
      headers.push({ type, y: y + HEADER - 9 });
      y += HEADER;
      for (const id of right[type]) {
        rightY.set(rightKey(type, id), y + ROW / 2);
        y += ROW;
      }
      y += 6;
    }
    const height = Math.max(TOP + HEADER + left.length * ROW, y) + 8;
    // A label sits at the middle of its line. All lines are labelled only if no two labels would
    // then sit on top of each other.
    const list = [...edges.values()];
    const middle = new Map<string, number>();
    for (const edge of list) middle.set(edge.key, (leftY.get(edge.from)! + rightY.get(rightKey(edge.to_type, edge.to_id))!) / 2);
    const ys = [...middle.values()].sort((a, b) => a - b);
    const labelsFit = list.length <= LABEL_ALL_EDGES_UP_TO && ys.every((y, i) => i === 0 || y - ys[i - 1]! >= LABEL_GAP);
    return { edges: list, left, right, leftY, rightY, headers, height, middle, labelsFit };
  }, [relations]);

  if (relations.length === 0) {
    return <p className="small muted">The run file lists no relations.</p>;
  }

  const touches = (edge: Edge, node: string) => leftKey(edge.from) === node || rightKey(edge.to_type, edge.to_id) === node;
  const activeEdges = active === null ? null : layout.edges.filter((e) => e.key === active || touches(e, active));
  const activeNodes =
    activeEdges === null ? null : new Set(activeEdges.flatMap((e) => [leftKey(e.from), rightKey(e.to_type, e.to_id)]).concat(active ?? []));
  const labelAll = layout.labelsFit;
  const labelled = layout.edges.filter((e) => (activeEdges !== null ? activeEdges.includes(e) : labelAll || e.self));
  const labelY = spread(labelled.map((e) => ({ key: e.key, y: layout.middle.get(e.key)! })));

  const userLines = (userId: string): { second: string; personId: string | null } => {
    const user = view.index.users.get(userId);
    if (!user) return { second: "not in the user list", personId: null };
    const person = personOfUser(view.index, userId);
    if (!person) return { second: "no person mapped", personId: null };
    const status = linksOfPerson(view, person.person_id)[0]?.status;
    return { second: status ? `${person.name} · ${STATUS_LABEL[status].toLowerCase()}` : person.name, personId: person.person_id };
  };

  const hover = (key: string) => ({
    onMouseEnter: () => setActive(key),
    onMouseLeave: () => setActive((current) => (current === key ? null : current)),
    onFocus: () => setActive(key),
    onBlur: () => setActive((current) => (current === key ? null : current)),
  });
  const onEnter = (action: () => void) => (event: KeyboardEvent) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      action();
    }
  };

  const userNode = (userId: string, side: "left" | "right", cy: number) => {
    const key = side === "left" ? leftKey(userId) : rightKey("user", userId);
    const { second, personId } = userLines(userId);
    const dim = activeNodes !== null && !activeNodes.has(key);
    const tx = side === "left" ? LEFT_X - 14 : RIGHT_X + 14;
    const open = personId === null ? undefined : () => openPerson(personId);
    return (
      <g
        key={key}
        className={`net-node point${open ? " clickable" : ""}${dim ? " dim" : ""}`}
        transform={`translate(${side === "left" ? LEFT_X : RIGHT_X} ${cy})`}
        tabIndex={0}
        role={open ? "button" : "img"}
        aria-label={`User ${userId}, ${second}${open ? ". Open the case file." : ""}`}
        onClick={open}
        onKeyDown={open ? onEnter(open) : undefined}
        {...hover(key)}
      >
        <rect className="hit" x={side === "left" ? -LEFT_X + 4 : -14} y={-ROW / 2} width={LEFT_X + 10} height={ROW} />
        <circle className="focus-ring" r={11} />
        <NodeShape type="user" />
        <text className="strong" x={tx - (side === "left" ? LEFT_X : RIGHT_X)} y={-3} textAnchor={side === "left" ? "end" : "start"}>
          {userId}
        </text>
        <text x={tx - (side === "left" ? LEFT_X : RIGHT_X)} y={11} textAnchor={side === "left" ? "end" : "start"} style={{ fontSize: 11 }}>
          {second}
        </text>
      </g>
    );
  };

  return (
    <div>
      <div className="legend" aria-label="Legend">
        {(["user", "vendor", "customer"] as const).map((type) => (
          <span key={type}>
            <svg width="16" height="16" viewBox="-8 -8 16 16" aria-hidden="true">
              <NodeShape type={type} r={5.5} />
            </svg>
            {TYPE_LABEL[type].slice(0, -1)}
          </span>
        ))}
        <span>
          <svg width="26" height="10" aria-hidden="true">
            <line x1="1" y1="5" x2="25" y2="5" style={{ stroke: "var(--ink-3)", strokeWidth: 2 }} />
          </svg>
          relation (heavier with a higher count)
        </span>
        <span>
          <svg width="26" height="10" aria-hidden="true">
            <line x1="1" y1="5" x2="25" y2="5" style={{ stroke: "var(--ink)", strokeWidth: 3.5 }} />
          </svg>
          user acts on the own user ID, labelled "self"
        </span>
      </div>
      <div className="viz">
        <svg viewBox={`0 0 ${W} ${layout.height}`} role="group" aria-label="Network of users, vendors and customers">
          <text className="strong" x={LEFT_X - 14} y={TOP + HEADER - 9} textAnchor="end">
            Acting user
          </text>
          {layout.headers.map((h) => (
            <text key={h.type} className="strong" x={RIGHT_X + 14} y={h.y}>
              Acted on: {TYPE_LABEL[h.type].toLowerCase()}
            </text>
          ))}

          {layout.edges.map((edge) => {
            const y1 = layout.leftY.get(edge.from)!;
            const y2 = layout.rightY.get(rightKey(edge.to_type, edge.to_id))!;
            const x1 = LEFT_X + 9;
            const x2 = RIGHT_X - 9;
            const mid = (x1 + x2) / 2;
            const d = `M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`;
            const dim = activeEdges !== null && !activeEdges.includes(edge);
            const highlighted = activeEdges !== null && activeEdges.includes(edge);
            const width = (edge.self ? 2.5 : 1.5) + Math.min(3, Math.log10(Math.max(1, edge.total)) * 1.3);
            const text = edge.relations.map((r) => `${humanize(r.kind)} ${r.count}`).join(" · ");
            const open = () => openRelation(edge.from, edge.to_type, edge.to_id);
            return (
              <g
                key={edge.key}
                className="point"
                tabIndex={0}
                role="button"
                aria-label={`${edge.from} to ${edge.to_type} ${edge.to_id}: ${text}${edge.self ? " (self)" : ""}. Open the relations.`}
                onClick={open}
                onKeyDown={onEnter(open)}
                {...hover(edge.key)}
              >
                <path d={d} className={`net-edge${edge.self ? " self" : ""}${dim ? " dim" : ""}`} strokeWidth={width} strokeLinecap="round" />
                <path d={d} fill="none" stroke="transparent" strokeWidth={16} style={{ cursor: "pointer" }} />
                {labelY.has(edge.key) && (
                  <>
                    <rect
                      x={mid - (text.length + (edge.self ? 6 : 0)) * 3.3 - 6}
                      y={labelY.get(edge.key)! - 21}
                      width={(text.length + (edge.self ? 6 : 0)) * 6.6 + 12}
                      height={16}
                      rx={3}
                      fill="var(--surface)"
                      opacity={0.94}
                    />
                    <text className={edge.self || highlighted ? "strong" : undefined} x={mid} y={labelY.get(edge.key)! - 9} textAnchor="middle">
                      {edge.self ? `self: ${text}` : text}
                    </text>
                  </>
                )}
              </g>
            );
          })}

          {layout.left.map((id) => userNode(id, "left", layout.leftY.get(id)!))}
          {layout.right.user.map((id) => userNode(id, "right", layout.rightY.get(rightKey("user", id))!))}
          {(["vendor", "customer"] as const).flatMap((type) =>
            layout.right[type].map((id) => {
              const key = rightKey(type, id);
              const dim = activeNodes !== null && !activeNodes.has(key);
              return (
                <g
                  key={key}
                  className={`net-node point${dim ? " dim" : ""}`}
                  transform={`translate(${RIGHT_X} ${layout.rightY.get(key)!})`}
                  tabIndex={0}
                  role="img"
                  aria-label={`${TYPE_LABEL[type].slice(0, -1)} ${id}`}
                  {...hover(key)}
                >
                  <rect className="hit" x={-14} y={-ROW / 2} width={W - RIGHT_X} height={ROW} style={{ cursor: "default" }} />
                  <circle className="focus-ring" r={11} />
                  <NodeShape type={type} />
                  <text className="strong" x={14} y={4}>
                    {id}
                  </text>
                </g>
              );
            }),
          )}
        </svg>
      </div>
      <p className="small muted">
        {plural(relations.length, "relation")} from the run file, between {plural(layout.left.length, "acting user")} and{" "}
        {plural(layout.rightY.size, "target")}. Relations come from the free data and do not change with the replay step.
        {!labelAll && " Point at a user, vendor or customer (or move the keyboard focus there) to read its relations."} Select a
        line for its sources, a user for the case file.
      </p>
      <details className="more" style={{ marginTop: 8 }}>
        <summary>Table of all relations</summary>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>Acting user</th>
                <th>Relation</th>
                <th>Acted on</th>
                <th className="r">Count</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {relations.map((r, i) => (
                <tr key={i}>
                  <td>
                    <span className="mono">{r.from_user_id}</span>
                    <div className="small muted">{userLines(r.from_user_id).second}</div>
                  </td>
                  <td>
                    {humanize(r.kind)}
                    {r.to_type === "user" && r.to_id === r.from_user_id && (
                      <>
                        {" "}
                        <span className="tag strong">self</span>
                      </>
                    )}
                  </td>
                  <td>
                    {r.to_type} <span className="mono">{r.to_id}</span>
                  </td>
                  <td className="r">{r.count}</td>
                  <td>
                    <SourceCite source={r.source} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
