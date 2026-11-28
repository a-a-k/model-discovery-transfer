"""Closed-form control for this experiment's single stochastic replica tier."""


def reachable(entry, targets, edges, excluded=None):
    if entry == excluded:
        return False
    adjacent={}
    for edge in edges:
        if edge.get("kind")=="sync" and edge.get("blocking") and excluded not in (edge["from"],edge["to"]):
            adjacent.setdefault(edge["from"],set()).add(edge["to"])
    reached={entry}
    pending=[entry]
    while pending:
        current=pending.pop()
        unseen=adjacent.get(current,set())-reached
        reached.update(unseen)
        pending.extend(unseen)
    return set(targets)<=reached


def graph_delta(entry, targets, edges, tier, h):
    up=reachable(entry,targets,edges)
    down=reachable(entry,targets,edges,tier)
    return 1000*(int(up)-int(down))*h*(1-h)
