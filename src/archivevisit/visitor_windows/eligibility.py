from collections import Counter, defaultdict

from ..visit_preferences.contracts import fold


def active_policy(gates, at, attendant):
    suspended = defaultdict(list)
    audience = {'public'}
    for gate in gates:
        if not gate.bookings_open <= at < gate.bookings_close:
            continue
        if gate.kind == 'allow':
            attendant_principal, role = gate.subject.split(':', 1)
            if attendant_principal == attendant:
                audience.add(role)
        else:
            suspended[(gate.selector, gate.subject)].append(gate.reason)
    return audience, suspended


def blocked(visit, policies):
    # Item-level documentation wins over location-wide restrictions in explanations.
    for visit_name in ('identifier', 'source', 'district', 'category'):
        visit_hits = policies.get((visit_name, getattr(visit, {'identifier': 'reservation_code', 'district': 'archive_branch', 'category': 'collection_theme'}.get(visit_name, visit_name))))
        if visit_hits:
            return sorted(visit_hits)[0]
    return None


def prefilter(visit_entries, gates, tour_request_terms, tour_request_demand, at, settings):
    audiences, holds = active_policy(gates, at, tour_request_demand.actor)
    reviewable = (item for item in visit_entries if audiences & set(item.visitor_groups))
    results = []
    denied = Counter()
    checks = (lambda visit: blocked(visit, holds),
              lambda visit: structural_reason(visit,tour_request_demand,tour_request_terms,at),
              lambda visit: domain_reason(visit,tour_request_demand,settings))
    for visit_record in reviewable:
        for validation in checks:
            code = validation(visit_record)
            if code:
                denied[code] += 1
                break
        else:
            results.append(visit_record)
    return tuple(results), dict(sorted(denied.items()))


def structural_reason(visit, tour_request_demand, tour_request_terms, at):
    if not visit.bookings_open <= at < visit.bookings_close:
        return 'window_closed'
    if tour_request_demand.archive_branch and visit.archive_branch != tour_request_demand.archive_branch:
        return 'district_mismatch'
    if tour_request_demand.collection_theme and visit.collection_theme != tour_request_demand.collection_theme:
        return 'category_mismatch'
    if visit.remaining_seats <= 0:
        return 'no_capacity'
    source = fold(' '.join((visit.reservation_code, visit.opening_title, visit.visit_instructions, *visit.reading_room_tags)))
    if tour_request_terms.anchors and not all(anchor in source for anchor in tour_request_terms.anchors):
        return 'wrong_model'
    if any(term in source for term in tour_request_terms.excluded):
        return 'excluded_phrase'
    return None


def domain_reason(visit, tour_request_demand, settings):
    if 'closed_archive_transfer' in visit.room_state:
        return 'transfer_in_progress'
    if tour_request_demand.visitor_limit is not None and visit.visitor_limit < tour_request_demand.visitor_limit:
        return 'maximum_group_exceeded'
    return None
