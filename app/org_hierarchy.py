"""
Org Hierarchy Helper
Computes which auditors/managers a given user can see based on their job level.

Access rules:
  L2/L3 (auditor)     → own data only
  L4 (manager)        → own direct reports (L2/L3) + any other L4 span via multiselect
                        + L2/L3 who report directly to L5 or L6
  L5 (skip_manager)   → own direct reports' spans (L4s under them) + peer L5 spans
                        + drill down to L2 level
  L6 (skip_manager)   → starts with immediate direct reports' spans, drills down
"""
from app.models import User


def get_org_tree():
    """
    Returns a dict: alias → User object for all users.
    Also builds children map: manager_alias → [direct report aliases]
    """
    all_users = User.query.all()
    by_alias = {u.username: u for u in all_users}
    children = {}  # manager → list of direct report aliases
    for u in all_users:
        if u.org_manager:
            mgr = u.org_manager.lower()
            if mgr not in children:
                children[mgr] = []
            children[mgr].append(u.username)
    return by_alias, children


def get_all_descendants(alias, children, max_level=None, by_alias=None):
    """
    Returns all descendants of alias (recursive).
    If max_level is set, stops at that job level.
    """
    result = set()
    queue = list(children.get(alias, []))
    while queue:
        child = queue.pop()
        if child in result:
            continue
        result.add(child)
        # Check level constraint
        if max_level and by_alias:
            u = by_alias.get(child)
            if u and u.job_level and u.job_level <= max_level:
                queue.extend(children.get(child, []))
        else:
            queue.extend(children.get(child, []))
    return result


def get_visible_auditor_logins(current_user):
    """
    Returns the set of auditor_login values the current user is allowed to see.
    Returns None to mean "all" (used for L6 default span).
    """
    level = current_user.job_level or 3
    alias = current_user.username

    by_alias, children = get_org_tree()

    if level <= 3:
        # L2/L3: own data only
        return {alias}

    if level == 4:
        # L4: own direct reports (L2/L3) + any L2/L3 reporting directly to L5/L6
        own_reports = set(children.get(alias, []))
        # Also include L2/L3 who report directly to L5 or L6
        for u in by_alias.values():
            if u.job_level in (2, 3) and u.org_manager:
                mgr = by_alias.get(u.org_manager)
                if mgr and mgr.job_level in (5, 6):
                    own_reports.add(u.username)
        return own_reports

    if level == 5:
        # L5: own direct reports' full spans (all L2/L3/L4 under them) + peer L5 spans
        # Default: own span
        own_span = get_all_descendants(alias, children, by_alias=by_alias)
        # Filter to only L2/L3 (auditors)
        auditors = {a for a in own_span if (by_alias.get(a) and by_alias[a].job_level in (2, 3))}
        # Also include L2/L3 reporting directly to this L5
        for child in children.get(alias, []):
            u = by_alias.get(child)
            if u and u.job_level in (2, 3):
                auditors.add(child)
        return auditors

    if level == 6:
        # L6: starts with immediate direct reports' spans
        own_span = set()
        for child in children.get(alias, []):
            u = by_alias.get(child)
            if u:
                if u.job_level in (2, 3):
                    own_span.add(child)
                else:
                    # Get their descendants too
                    desc = get_all_descendants(child, children, by_alias=by_alias)
                    auditors_under = {a for a in desc if by_alias.get(a) and by_alias[a].job_level in (2, 3)}
                    own_span.update(auditors_under)
        return own_span

    return None


def get_span_filter_options(current_user):
    """
    Returns filter options for the span multiselect dropdown.
    For L4: all L4 managers (for cross-span filtering)
    For L5: their direct L4 reports + peer L5s
    For L6: their direct L5 reports + direct L4 reports
    """
    level = current_user.job_level or 3
    alias = current_user.username
    by_alias, children = get_org_tree()

    if level == 4:
        # All L4 managers across the org
        l4_managers = [u for u in by_alias.values() if u.job_level == 4]
        return sorted(l4_managers, key=lambda u: u.display_name or u.username)

    if level == 5:
        # Own L4 direct reports + peer L5s
        own_l4s = [by_alias[c] for c in children.get(alias, [])
                   if by_alias.get(c) and by_alias[c].job_level == 4]
        peer_l5s = [u for u in by_alias.values()
                    if u.job_level == 5 and u.username != alias]
        return sorted(own_l4s + peer_l5s, key=lambda u: u.display_name or u.username)

    if level == 6:
        # Direct L5 reports + direct L4 reports
        direct = [by_alias[c] for c in children.get(alias, []) if by_alias.get(c)]
        return sorted(direct, key=lambda u: u.display_name or u.username)

    return []


def get_auditors_under_span(span_alias, children, by_alias):
    """
    Returns all L2/L3 auditor logins under a given span alias (L4/L5/L6).
    """
    span_user = by_alias.get(span_alias)
    if not span_user:
        return set()

    if span_user.job_level in (2, 3):
        return {span_alias}

    desc = get_all_descendants(span_alias, children, by_alias=by_alias)
    auditors = {a for a in desc if by_alias.get(a) and by_alias[a].job_level in (2, 3)}
    # Also include direct L2/L3 reports
    for child in children.get(span_alias, []):
        u = by_alias.get(child)
        if u and u.job_level in (2, 3):
            auditors.add(child)
    return auditors
