from math import isfinite

from ..storage import Problem
from .contracts import BranchBalancingCandidate, BranchBalancingDecisionInput
from .selection import explain, plan


class BranchBalancingDeskDecision:
    def __init__(self, settings):
        self.settings = settings

    def choose(self, visit_entries, visit_hits, wait_profile_signals, inquiry, tour_request_demand, tour_request, at, waiting_room_events, control=None):
        by_identifier = {visit.reservation_code: visit for visit in visit_entries}
        visit_candidates = []
        for match in visit_hits:
            item = by_identifier.get(match.reservation_code)
            wait_profile_feature = wait_profile_signals.get(match.reservation_code)
            if item is None or wait_profile_feature is None:
                raise Problem('candidate_context_changed', 'inconsistent catalog, retrieval or feature input', 409)
            visit_candidates.append(BranchBalancingCandidate(item, match, wait_profile_feature))
        environment = BranchBalancingDecisionInput(inquiry, tour_request_demand, at, tour_request['limit'], tour_request['subject'],
                                    tour_request['request_id'], tuple(waiting_room_events), control or {})
        seating_sheet_selection = plan(tuple(visit_candidates), environment, self.settings)
        self.validate(seating_sheet_selection, by_identifier, environment)
        seating_sheet_selection.details['allocation_notes'] = explain(seating_sheet_selection, visit_candidates, environment)
        return seating_sheet_selection

    def validate(self, plan_result, indexed, tour_request):
        line_refs = [line.candidate.reservation_code for line in plan_result.lines]
        if len(line_refs) > tour_request.limit or len(line_refs) > len(set(line_refs)):
            raise Problem('invalid_selection_count','invalid or repeated line count',409)
        limit = tour_request.demand.amount if self.settings.get('collective_amount') else sum(indexed[key].remaining_seats for key in line_refs)
        for reservation_result in plan_result.lines:
            if reservation_result.quantity <= 0 or reservation_result.quantity > indexed[reservation_result.candidate.reservation_code].remaining_seats:
                raise Problem('invalid_selection_quantity','supply is outside catalog bounds',409)
            if not isfinite(reservation_result.candidate.feature.value):
                raise Problem('invalid_selection_quantity','invalid feature',409)
            limit -= reservation_result.quantity
        if limit < 0:
            raise Problem('invalid_selection_quantity','inventory allocation above demand',409)
        self.verify_evidence(plan_result,indexed)

    def verify_evidence(self, plan_result, indexed):
        identifiers = [line.candidate.reservation_code for line in plan_result.lines]
        if not self.settings['citations']:
            return
        source_ids = []
        for span in plan_result.details.get('citations', ()):
            visit_ref = span['identifier']
            visit = indexed.get(visit_ref)
            if visit is None or visit.visit_instructions[span['start']:span['end']] != span['quote']:
                raise Problem('citation_changed', 'citation no longer maps to its exact source', 409)
            source_ids.append(visit_ref)
        if source_ids != identifiers:
            raise Problem('citation_missing', 'every answer must have the matching source span', 409)
