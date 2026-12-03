from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from .contracts import BranchBalancingDecision, BranchBalancingLine


def ordered(visit_candidates, penalty):
    return sorted(visit_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.reservation_code))


def allocate(visit_candidates, limit, amount, reason):
    remaining = amount
    accepted = []
    for visit_candidate in visit_candidates:
        allocated = min(remaining, visit_candidate.entry.remaining_seats)
        if allocated > 0:
            accepted.append(BranchBalancingLine(visit_candidate, allocated, reason))
            remaining -= allocated
        if remaining == 0 or len(accepted) == limit:
            break
    return tuple(accepted), remaining


def placed(repository_records, limit, quantity, why):
    return tuple(BranchBalancingLine(item, quantity, why) for item in repository_records[:limit])


def diversify(repository_records, limit, per_group, attribute, penalty):
    remaining = list(repository_records)
    used = Counter()
    seating_sheet_issued = []
    while remaining and len(seating_sheet_issued) < limit:
        valid = [item for item in remaining if used[getattr(item.entry, attribute)] < per_group]
        if not valid:
            break
        choice = min(valid, key=lambda c: (*penalty(c, used[getattr(c.entry, attribute)]),
                                           -c.match.relevance, c.reservation_code))
        used[getattr(choice.entry, attribute)] += 1
        remaining.remove(choice)
        seating_sheet_issued.append(choice)
    return seating_sheet_issued, dict(used)


def plan(visit_candidates, view, settings):
    if not visit_candidates:
        return BranchBalancingDecision(reasons={'no_candidates': 1})
    return decide(visit_candidates, view, settings)


def decide(visit_candidates, view, settings):
    confirmed = {event['item_id'] for event in view.events}
    eligible = [item for item in visit_candidates if item.entry.remaining_seats >= view.demand.amount]
    def urgency(item, repeats):
        minutes = (item.entry.bookings_close - view.at) / 60
        waits = item.feature.value * 60
        return (waits - min(minutes, waits) * 0.2 + repeats * settings['repetition_penalty'], minutes)
    def priority(item, repeats):
        # Sessions confirmed as already seen give way to every unconfirmed candidate.
        return (item.reservation_code in confirmed, *urgency(item, repeats))

    seating_sheet_issued, branches = diversify(eligible, view.limit, settings['group_cap'], 'archive_branch', priority)
    season_status = 'waitlist_arranged' if seating_sheet_issued else 'party_too_large'
    return BranchBalancingDecision(placed(seating_sheet_issued, view.limit, view.demand.amount, 'branch_waitlist_priority'), season_status,
                    reasons={'party_exceeds_capacity': len(visit_candidates) - len(eligible)}, details={'branches': branches})


def explain(plan, visit_candidates, view):
    surplus = Counter()
    for visit_ranked in visit_candidates:
        surplus[visit_ranked.entry.archive_branch] += max(0,visit_ranked.entry.remaining_seats-view.demand.amount)
    earliest = min((slot.candidate.entry.bookings_close for slot in plan.lines),default=None)
    return {'branch_unclaimed_places':dict(surplus),'head_registration_deadline':earliest}
