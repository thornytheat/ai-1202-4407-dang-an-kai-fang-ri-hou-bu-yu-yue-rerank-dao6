from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from archivevisit.desk import VisitDesk
from archivevisit.fixtures import load_scenario, load_settings, stage_initial
from archivevisit.storage import Problem
from archivevisit.reservation_rounds.contracts import ReservationRoundsEntry
from archivevisit.visitor_windows.contracts import VisitorWindowsDemand
from archivevisit.visit_preferences.contracts import VisitPreferencesInquiry
from archivevisit.visit_preferences.service import token_values
from archivevisit.wait_estimates.contracts import WaitEstimatesFeature
from archivevisit.session_finder.contracts import SessionFinderMatch
from archivevisit.branch_balancing.contracts import BranchBalancingCandidate, BranchBalancingDecisionInput
from archivevisit.branch_balancing.selection import plan


class TestDemotion(unittest.TestCase):
    def setUp(self):
        # Two seats per branch keep a demoted session visible at the back of the list.
        self.settings = load_settings() | {'group_cap': 2}
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(BranchBalancingCandidate(ReservationRoundsEntry.read(row), SessionFinderMatch(row['identifier'],(),0.17,0.85),
                                          WaitEstimatesFeature(value,'live',0,None))
                                for row, value in zip(rows, (1, 2.5, 2)))
        first = scenario['query']
        self.view = BranchBalancingDecisionInput(VisitPreferencesInquiry('库房参观', token_values('库房参观'), (), (), (), (), {}),
                                  VisitorWindowsDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def test_confirmed_sessions_rank_behind_unconfirmed(self):
        baseline = [line.candidate.reservation_code for line in plan(self.candidates, self.view, self.settings).lines]
        self.assertEqual(baseline[0], 'visit-north')
        events = ({'action_id':'seen-1','kind':'acknowledge','item_id':'visit-north','happened':self.view.at},)
        view = BranchBalancingDecisionInput(self.view.query, self.view.demand, self.view.at, self.view.limit,
                                            self.view.subject, self.view.as_of_receipt, events, {})
        reordered = [line.candidate.reservation_code for line in plan(self.candidates, view, self.settings).lines]
        self.assertEqual(reordered[-1], 'visit-north')
        self.assertEqual(reordered[:-1], [item for item in baseline if item != 'visit-north'])

    def test_confirmation_does_not_change_eligibility_or_quantity(self):
        events = tuple({'action_id':f'seen-{item.reservation_code}','kind':'acknowledge','item_id':item.reservation_code,'happened':1}
                       for item in self.candidates)
        view = BranchBalancingDecisionInput(self.view.query, self.view.demand, self.view.at, self.view.limit,
                                            self.view.subject, self.view.as_of_receipt, events, {})
        result = plan(self.candidates, view, self.settings)
        self.assertEqual(result.status, 'waitlist_arranged')
        self.assertTrue(all(line.quantity == self.view.demand.amount for line in result.lines))


class ConfirmationCase(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.actor = 'reader'
        self.data = load_scenario()
        self.now = self.data['query']['at']
        # Two seats per branch keep a demoted session visible at the back of the list.
        self.settings = load_settings() | {'group_cap': 2}
        self.desk = VisitDesk(Path(folder.name)/'confirm.sqlite3', self.settings, lambda: self.now)
        stage_initial(self.desk, self.data)

    def query(self, **options):
        options.setdefault('at', self.now)
        return self.desk.search(self.data['query'] | options, self.actor)

    def acknowledge(self, item, action_id, request_id='first-look'):
        return self.desk.feedback(self.actor, dict(request_id=request_id, action_id=action_id, item_id=item, kind='acknowledge'))

    def correct(self, item, action_id, request_id='first-look', note=None):
        body = dict(request_id=request_id, action_id=action_id, item_id=item, kind='correct')
        if note:
            body['note'] = note
        return self.desk.feedback(self.actor, body)

    def listed(self, receipt):
        return [line['identifier'] for line in receipt['visit_waitlist']]


class TestConfirmationReorder(ConfirmationCase):
    def test_receipt_explains_empty_confirmation_state(self):
        first = self.query()
        self.assertEqual(first['details']['confirmations'], {'applied': [], 'disregarded': []})

    def test_confirmed_session_moves_to_the_back(self):
        first = self.query()
        self.assertEqual(self.listed(first)[0], 'visit-north')
        self.acknowledge('visit-north', 'seen-1')
        self.now += 60
        second = self.query(request_id='second-look')
        listed = self.listed(second)
        self.assertEqual(listed[-1], 'visit-north')
        self.assertEqual(listed[:-1], [item for item in self.listed(first) if item != 'visit-north'])
        audit = second['details']['confirmations']
        self.assertEqual([item['action_id'] for item in audit['applied']], ['seen-1'])
        self.assertEqual(audit['applied'][0]['item_id'], 'visit-north')
        self.assertEqual(audit['disregarded'], [])

    def test_correction_restores_the_original_order(self):
        first = self.query()
        self.acknowledge('visit-north', 'seen-1')
        self.now += 30
        accepted = self.correct('visit-north', 'fix-1', note='点错了')
        self.assertFalse(accepted['duplicate'])
        self.now += 30
        second = self.query(request_id='second-look')
        self.assertEqual(self.listed(second), self.listed(first))
        audit = second['details']['confirmations']
        self.assertEqual(audit['applied'], [])
        self.assertEqual([(item['action_id'], item['reason']) for item in audit['disregarded']], [('seen-1', 'corrected')])

    def test_correction_retry_and_missing_confirmation(self):
        self.query()
        with self.assertRaises(Problem) as missing:
            self.correct('visit-north', 'fix-0')
        self.assertEqual(missing.exception.code, 'confirmation_missing')
        self.acknowledge('visit-north', 'seen-1')
        self.correct('visit-north', 'fix-1', note='误点')
        retry = self.correct('visit-north', 'fix-1', note='误点')
        self.assertTrue(retry['duplicate'])
        with self.assertRaises(Problem) as conflict:
            self.correct('visit-north', 'fix-1', note='另一种说法')
        self.assertEqual(conflict.exception.code, 'action_conflict')

    def test_only_one_correction_per_confirmation(self):
        self.query()
        self.acknowledge('visit-north', 'seen-1')
        self.correct('visit-north', 'fix-1')
        with self.assertRaises(Problem) as conflict:
            self.correct('visit-north', 'fix-2', note='再改一次')
        self.assertEqual(conflict.exception.code, 'correction_conflict')
        # A fresh confirmation of the same session can be corrected again.
        self.acknowledge('visit-north', 'seen-2')
        self.correct('visit-north', 'fix-3')
        self.now += 60
        audit = self.query(request_id='second-look')['details']['confirmations']
        self.assertEqual(audit['applied'], [])
        self.assertEqual([item['reason'] for item in audit['disregarded']], ['corrected', 'corrected'])

    def test_concurrent_opposite_corrections_only_one_takes_effect(self):
        self.query()
        self.acknowledge('visit-north', 'seen-1')
        results = []
        def work(action_id, note):
            try:
                results.append(('recorded', self.correct('visit-north', action_id, note=note)))
            except Problem as error:
                results.append(('rejected', error.code))
        threads = [Thread(target=work, args=('fix-a', '撤销确认')), Thread(target=work, args=('fix-b', '保留确认'))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        outcomes = sorted(outcome for outcome, _ in results)
        self.assertEqual(outcomes, ['recorded', 'rejected'])
        self.assertEqual([code for outcome, code in results if outcome == 'rejected'], ['correction_conflict'])
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM corrections').fetchone()[0], 1)

    def test_late_correction_never_rewrites_positions_seen_before_posting(self):
        first = self.query()
        self.acknowledge('visit-north', 'seen-1')
        self.now += 60
        demoted = self.query(request_id='second-look')
        self.assertEqual(self.listed(demoted)[-1], 'visit-north')
        self.now += 60
        self.correct('visit-north', 'fix-1')
        # Re-asking for the earlier moment replays the positions seen then.
        replay = self.query(request_id='replay-look', at=self.now - 60)
        self.assertEqual(self.listed(replay), self.listed(demoted))
        self.assertEqual(replay['details']['confirmations']['applied'][0]['action_id'], 'seen-1')
        # The stored receipt keeps its original positions.
        self.assertEqual(self.listed(self.desk.receipt(self.actor, 'second-look')), self.listed(demoted))
        # Only new decisions after the correction leave the session unflagged.
        self.now += 60
        after = self.query(request_id='third-look')
        self.assertEqual(self.listed(after), self.listed(first))
        self.assertEqual(after['details']['confirmations']['applied'], [])

    def test_reopened_session_does_not_inherit_confirmation(self):
        first = self.query()
        self.acknowledge('visit-north', 'seen-north')
        self.acknowledge('visit-central', 'seen-central')
        rows = {row['identifier']: row for row in self.data['catalog']['changes']}
        revised = dict(rows['visit-north'], sequence=2, detail='目录馆仍按双人登记入场，说明文字已更新。')
        withdrawn = {'identifier': 'visit-central', 'operation': 'withdraw', 'sequence': 2}
        self.desk.manage('stage', {'draft': 'revise-2', 'expected_generation': 1, 'changes': [revised, withdrawn]})
        self.desk.manage('publish', {'draft': 'revise-2', 'effective_at': self.now + 60})
        republished = dict(rows['visit-central'], sequence=3)
        self.desk.manage('stage', {'draft': 'revise-3', 'expected_generation': 2, 'changes': [republished]})
        self.desk.manage('publish', {'draft': 'revise-3', 'effective_at': self.now + 120})
        self.now += 180
        followup = self.query(request_id='follow-look')
        self.assertEqual(followup['binding']['query_editions']['catalog']['generation'], 3)
        audit = followup['details']['confirmations']
        # A detail-only edit keeps the session's confirmation; the republished session starts clean.
        self.assertEqual([item['action_id'] for item in audit['applied']], ['seen-north'])
        self.assertEqual([(item['action_id'], item['reason']) for item in audit['disregarded']], [('seen-central', 'session_reopened')])
        listed = self.listed(followup)
        self.assertEqual(listed[-1], 'visit-north')
        self.assertIn('visit-central', listed)
        self.assertLess(listed.index('visit-central'), listed.index('visit-north'))

    def test_withdrawn_session_confirmation_is_reported_not_applied(self):
        self.query()
        self.acknowledge('visit-central', 'seen-central')
        withdrawn = {'identifier': 'visit-central', 'operation': 'withdraw', 'sequence': 2}
        self.desk.manage('stage', {'draft': 'revise-2', 'expected_generation': 1, 'changes': [withdrawn]})
        self.desk.manage('publish', {'draft': 'revise-2', 'effective_at': self.now + 60})
        self.now += 120
        followup = self.query(request_id='follow-look')
        self.assertNotIn('visit-central', self.listed(followup))
        audit = followup['details']['confirmations']
        self.assertEqual(audit['applied'], [])
        self.assertEqual([(item['action_id'], item['reason']) for item in audit['disregarded']], [('seen-central', 'session_withdrawn')])


class TestConfirmationEntry(ConfirmationCase):
    def test_correction_requires_a_presented_identifier(self):
        self.query()
        self.acknowledge('visit-north', 'seen-1')
        with self.assertRaises(Problem) as error:
            self.correct('foreign-result', 'fix-1')
        self.assertEqual(error.exception.code, 'item_not_presented')

    def test_confirmation_is_scoped_to_reader_and_subject(self):
        self.query()
        self.acknowledge('visit-north', 'seen-1')
        self.now += 60
        other = self.desk.search(self.data['query'] | {'request_id': 'other-reader', 'at': self.now}, 'someone-else')
        self.assertEqual(other['details']['confirmations']['applied'], [])
        self.assertEqual(self.listed(other)[0], 'visit-north')
        foreign = self.data['query'] | {'request_id': 'other-subject', 'subject': 'another-topic', 'at': self.now}
        self.assertEqual(self.desk.search(foreign, self.actor)['details']['confirmations']['applied'], [])
