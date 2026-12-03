from dataclasses import replace
import unittest

from archivevisit.fixtures import load_scenario, load_settings
from archivevisit.reservation_rounds.contracts import ReservationRoundsEntry
from archivevisit.visitor_windows.contracts import VisitorWindowsDemand
from archivevisit.visit_preferences.contracts import VisitPreferencesInquiry
from archivevisit.visit_preferences.service import token_values
from archivevisit.wait_estimates.contracts import WaitEstimatesFeature
from archivevisit.session_finder.contracts import SessionFinderMatch
from archivevisit.branch_balancing.contracts import BranchBalancingCandidate, BranchBalancingDecisionInput
from archivevisit.branch_balancing.selection import plan


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(BranchBalancingCandidate(ReservationRoundsEntry.read(row), SessionFinderMatch(row['identifier'],(),0.17,0.85),
                                          WaitEstimatesFeature(value,'live',0,None))
                                for row, value in zip(rows, (1, 2.5, 2)))
        first = scenario['query']
        terms = token_values('库房参观')
        self.view = BranchBalancingDecisionInput(VisitPreferencesInquiry('库房参观', terms, (), (), (), (), {}), VisitorWindowsDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def decide(self, candidates=None, view=None):
        return plan(self.candidates if candidates is None else candidates, view or self.view, self.settings)

    def test_empty_candidates_have_typed_reason(self):
        self.assertEqual(self.decide(()).reasons, {'no_candidates':1})

    def test_online_business_outcome_from_measured_inputs(self):
        result = self.decide()
        self.assertEqual(result.status, 'waitlist_arranged')
        self.assertTrue(result.lines)
        supplied = {item.reservation_code:item.entry.remaining_seats for item in self.candidates}
        self.assertTrue(all(0 < item.quantity <= supplied[item.candidate.reservation_code] for item in result.lines))

    def test_optional_order_is_deterministic(self):
        result = self.decide()
        backwards = self.decide(tuple(reversed(self.candidates)))
        self.assertEqual(backwards, result)

    def test_display_budget_caps_recommendations(self):
        result = self.decide(view=replace(self.view,limit=1))
        self.assertLessEqual(len(result.lines),1)

    def test_domain_edge_changes_actual_recommendation(self):
        plan = self.decide()
        self.assertEqual(max(plan.details['branches'].values()),1)
        self.assertLess(len(plan.lines),len(self.candidates))

    def test_explanation_tracks_the_returned_items(self):
        result = self.decide()
        documents = result.describe()['items']
        observed = {item.reservation_code:item.feature.value for item in self.candidates}
        for item in documents:
            self.assertEqual(item['signals']['value'], observed[item['identifier']])
            self.assertTrue(item['reason'])
