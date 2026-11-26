"""Bounded deterministic graph traversal and scenario explanations; no estimated impacts."""
from datetime import datetime
MAX_HOPS, MAX_NODES, MAX_EDGES, MAX_ROWS = 2, 50, 100, 1000
UNKNOWNS = ['Effect size, issuer sensitivity, forecast and materiality are unestimated.',
            'Paths describe possible channels; correlation and connectivity do not establish causation.']


def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def grade(route, directions=()):
    """Only a single sourced relationship is source-confirmed. A chain of sourced edges is composed from facts but is not itself stated by any source."""
    if any(e['relationship_class'] == 'SECTOR_HYPOTHESIS' or e['verification_state'] == 'CONTESTED' or e['conflicts_with'] or e.get('conflict_withheld') for e in route):
        return 'SCENARIO_HYPOTHESIS'
    if len(route) == 1:
        return 'SOURCE_CONFIRMED_RELATIONSHIP'
    # A chain is a transmission only when every sourced edge points the same way along it; otherwise two facts merely share an entity.
    return 'COMPOSED_FROM_CONFIRMED_EDGES' if len(set(directions)) == 1 else 'SHARED_ENTITY_ONLY'


def traverse(root, candidates, max_hops, max_nodes):
    nodes, chosen, paths, frontier = {root}, {}, [], [(root, [], [], {root})]
    truncated = False
    for _ in range(max_hops):
        following = []
        for current, chain, steps, visited in frontier:
            for edge in candidates:
                if current not in (edge['from_entity'], edge['to_entity']):
                    continue
                forward = current == edge['from_entity']
                other = edge['to_entity'] if forward else edge['from_entity']
                if other in visited:
                    continue
                if (other not in nodes and len(nodes) >= max_nodes) or (edge['edge_id'] not in chosen and len(chosen) >= MAX_EDGES) or len(paths) >= MAX_EDGES:
                    truncated = True                                  # exactly when something was left out
                    continue
                nodes.add(other)
                chosen[edge['edge_id']] = edge
                route = chain + [edge]
                route_steps = steps + [{'edge_id': edge['edge_id'], 'direction': 'FORWARD' if forward else 'REVERSE'}]
                paths.append({'edge_ids': [e['edge_id'] for e in route], 'steps': route_steps, 'grade': grade(route, [s['direction'] for s in route_steps]),
                              'known_at': max((e['available_at'] for e in route), key=instant), 'unknowns': list(UNKNOWNS),
                              'effect_status': 'UNESTIMATED', 'materiality_status': 'UNESTIMATED'})
                following.append((other, route, route_steps, visited | {other}))
        frontier = following
    if any(any(node in (e['from_entity'], e['to_entity']) and e['edge_id'] not in chosen for e in candidates) for node, _, _, _ in frontier):
        truncated = True
    return nodes, list(chosen.values()), paths, truncated
