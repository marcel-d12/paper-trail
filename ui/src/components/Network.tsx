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
/** Above this many lines the default selection narrows to the users that have a finding. */
const AUTO_NARROW_ABOVE = 40;
/** Never more lines than this in the drawing; the table still lists every relation. */
const MAX_EDGES = 120;
const MAX_TABLE_ROWS = 400;

const TYPE_LABEL: Record<RelationTargetType, string> = { user: "Users", vendor: "Vendors", customer: "Customers" };
const TYPE_COLOR: Record<RelationTargetType, string> = {
  user: "var(--series-1)",
  vendor: "var(--series-2)",
  customer: "var(--series-3)",
};

type Scope = "finding" | "users" | "all";
const SCOPE_LABEL: Record<Scope, string> = {
  finding: "Users with a finding",
  users: "Between users",
  all: "All relations",
};

function NodeShape({ type, r = 6 }: { type: RelationTargetType; r?: number }) {
  const fill = TYPE_COLOR[type];
  if (type === "user") return <circle r={r} fill={fill} />;
  if (type === "vendor") return <rect x={-r} y={-r} width={2 * r} height={2 * r} rx={1.5} fill={fill} />;
  return <path d={`M 0 ${-r * 1.25} L ${r * 1.25} 0 L 0 ${r * 1.25} L ${-r * 1.25} 0 Z`} fill={fill} />;
}

/** All relations between one acting user and one target. */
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
const pairKey = (r: Pick<Relation, "from_user_id" | "to_type" | "to_id">) => JSON.stringify([r.from_user_id, r.to_type, r.to_id]);

function aggregate(relations: readonly Relation[]): Edge[] {
  const edges = new Map<string, Edge>();
  for (const r of relations) {
    const key = pairKey(r);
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
  return [...edges.values()];
}

function inScope(edge: Edge, scope: Scope, flagged: ReadonlySet<string>): boolean {
  if (scope === "all") return true;
  if (scope === "users") return edge.to_type === "user";
  return flagged.has(edge.from) || (edge.to_type === "user" && flagged.has(edge.to_id));
}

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

function layoutOf(edges: Edge[]) {
  const left: string[] = [];
  const right: Record<RelationTargetType, string[]> = { user: [], vendor: [], customer: [] };
  const seenLeft = new Set<string>();
  const seenRight = new Set<string>();
  for (const edge of edges) {
    if (!seenLeft.has(edge.from)) {
      seenLeft.add(edge.from);
      left.push(edge.from);
    }
    const key = rightKey(edge.to_type, edge.to_id);
    const group: string[] | undefined = right[edge.to_type];
    if (group && !seenRight.has(key)) {
      seenRight.add(key);
      group.push(edge.to_id);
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
  const drawable = edges.filter((e) => rightY.has(rightKey(e.to_type, e.to_id)));
  const middle = new Map<string, number>();
  for (const edge of drawable) middle.set(edge.key, (leftY.get(edge.from)! + rightY.get(rightKey(edge.to_type, edge.to_id))!) / 2);
  const ys = [...middle.values()].sort((a, b) => a - b);
  const labelsFit = drawable.length <= LABEL_ALL_EDGES_UP_TO && ys.every((value, i) => i === 0 || value - ys[i - 1]! >= LABEL_GAP);
  return { edges: drawable, left, right, leftY, rightY, headers, height, middle, labelsFit };
}

export function Network() {
  const { view, openPerson, openRelation } = useApp();
  const [active, setActive] = useState<string | null>(null);
  const [chosenScope, setChosenScope] = useState<Scope | null>(null);
  const [tableOpen, setTableOpen] = useState(false);
  const { relations } = view.run;

  // User IDs of persons that have a finding at this step of the replay.
  const flaggedKey = [
    ...new Set(view.links.flatMap((l) => [l.user_id, ...(view.index.usersByPerson.get(l.person_id) ?? []).map((u) => u.user_id)])),
  ]
    .filter((id): id is string => id !== null)
    .sort()
    .join("\u0000");

  const all = useMemo(() => aggregate(relations), [relations]);
  const model = useMemo(() => {
    const flagged = new Set(flaggedKey === "" ? [] : flaggedKey.split("\u0000"));
    const counts: Record<Scope, number> = {
      finding: all.filter((e) => inScope(e, "finding", flagged)).length,
      users: all.filter((e) => inScope(e, "users", flagged)).length,
      all: all.length,
    };
    const automatic: Scope = all.length <= AUTO_NARROW_ABOVE ? "all" : counts.finding > 0 ? "finding" : "users";
    const scope = chosenScope ?? automatic;
    const scoped = all.filter((e) => inScope(e, scope, flagged));
    // If there are still too many lines, keep the most telling ones: a user acting on the own
    // user ID first, then pairs with several kinds of relation (create, post and pay), then by count.
    const shown =
      scoped.length <= MAX_EDGES
        ? scoped
        : [...scoped]
            .sort((a, b) => Number(b.self) - Number(a.self) || b.relations.length - a.relations.length || b.total - a.total)
            .slice(0, MAX_EDGES);
    return { counts, scope, scoped, layout: layoutOf(shown) };
  }, [all, flaggedKey, chosenScope]);

  if (relations.length === 0) {
    return <p className="small muted">The run file lists no relations.</p>;
  }

  const { layout, scope, scoped } = model;
  const touches = (edge: Edge, node: string) => leftKey(edge.from) === node || rightKey(edge.to_type, edge.to_id) === node;
  const activeEdges = active === null ? null : layout.edges.filter((e) => e.key === active || touches(e, active));
  const activeNodes =
    activeEdges === null ? null : new Set(activeEdges.flatMap((e) => [leftKey(e.from), rightKey(e.to_type, e.to_id)]).concat(active ?? []));
  const labelAll = layout.labelsFit;
  const labelled = layout.edges.filter((e) => (activeEdges !== null ? activeEdges.includes(e) : labelAll || e.self));
  const labelY = spread(labelled.map((e) => ({ key: e.key, y: layout.middle.get(e.key)! })));
  const scopedKeys = new Set(scoped.map((e) => e.key));
  const tableRows = relations.filter((r) => scopedKeys.has(pairKey(r)));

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
    const tx = side === "left" ? -14 : 14;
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
        <text className="strong" x={tx} y={-3} textAnchor={side === "left" ? "end" : "start"}>
          {userId}
        </text>
        <text x={tx} y={11} textAnchor={side === "left" ? "end" : "start"} style={{ fontSize: 11 }}>
          {second}
        </text>
      </g>
    );
  };

  return (
    <div>
      <div className="filters" role="group" aria-label="Which relations to draw">
        <span>Draw</span>
        {(["finding", "users", "all"] as const).map((s) => (
          <button key={s} type="button" className="btn small" aria-pressed={scope === s} onClick={() => setChosenScope(s)}>
            {SCOPE_LABEL[s]} <span className="num">({model.counts[s]})</span>
          </button>
        ))}
      </div>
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
      {layout.edges.length === 0 ? (
        <p className="small muted">No relation falls into this selection at this step of the replay.</p>
      ) : (
        <div className="viz" style={{ maxWidth: 980 }}>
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
              const shownText = edge.self ? `self: ${text}` : text;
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
                        x={mid - shownText.length * 3.3 - 6}
                        y={labelY.get(edge.key)! - 21}
                        width={shownText.length * 6.6 + 12}
                        height={16}
                        rx={3}
                        fill="var(--surface)"
                        opacity={0.94}
                      />
                      <text className={edge.self || highlighted ? "strong" : undefined} x={mid} y={labelY.get(edge.key)! - 9} textAnchor="middle">
                        {shownText}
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
      )}
      <p className="small muted" style={{ maxWidth: "110ch" }}>
        {plural(relations.length, "relation")} in the run file between {plural(all.length, "pair")} of user and target;{" "}
        {layout.edges.length === all.length ? "all pairs are drawn" : `${layout.edges.length} of them are drawn`}
        {scoped.length > layout.edges.length &&
          ` (the selection holds ${scoped.length}; drawn are those where a user acts on the own user ID, then those with the most kinds of relation)`}
        . The relations come from the free data and do not change with the replay; "users with a finding" follows the replay step.
        {!labelAll && " Point at a user, vendor or customer (or move the keyboard focus there) to read its relations."} Select a
        line for its sources, a user for the case file.
      </p>
      <details className="more" style={{ marginTop: 8 }} onToggle={(event) => setTableOpen(event.currentTarget.open)}>
        <summary>
          Table of the relations in this selection ({tableRows.length} of {relations.length})
        </summary>
        {tableOpen && (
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
                {tableRows.slice(0, MAX_TABLE_ROWS).map((r, i) => (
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
            {tableRows.length > MAX_TABLE_ROWS && (
              <p className="small muted" style={{ marginTop: 6 }}>
                The first {MAX_TABLE_ROWS} of {tableRows.length} rows are shown; narrow the selection above to see the others.
              </p>
            )}
          </div>
        )}
      </details>
    </div>
  );
}
