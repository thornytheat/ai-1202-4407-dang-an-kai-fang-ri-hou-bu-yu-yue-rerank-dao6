from dataclasses import replace
from time import time

from .storage import VisitLedger, Problem, as_object, fingerprint, key, number, whole
from .visit_preferences.service import VisitPreferencesRewriter
from .reservation_rounds.service import ReservationRoundsCatalog
from .visitor_windows.contracts import VisitorWindowsDemand
from .visitor_windows.service import VisitorWindowsRestrictions
from .session_finder.service import SessionFinderFinder
from .wait_estimates.service import WaitEstimatesObservations, freshness, selection_counts
from .branch_balancing.service import BranchBalancingDeskDecision
from .waitlist_packet.contracts import WaitlistPacketBinding
from .waitlist_packet.service import WaitlistPacketReceipts



class VisitDesk:
    def __init__(self, path, settings, clock=None):
        self.clock = clock or (lambda: int(time()))
        self.settings = settings
        self.ledger = VisitLedger(path)
        self.rewrite = VisitPreferencesRewriter()
        self.catalog = ReservationRoundsCatalog()
        self.policies = VisitorWindowsRestrictions(settings)
        self.finder = SessionFinderFinder(settings)
        self.features = WaitEstimatesObservations(settings)
        self.decider = BranchBalancingDeskDecision(settings)
        self.receipts = WaitlistPacketReceipts(settings)
        self.experiments = None
        self.commands = {'stage': self.catalog.stage, 'publish': self.catalog.publish, 'restore': self.catalog.restore,
                         'lexicon': self.rewrite.update, 'restrictions': self.policies.update,
                         'observations': self.features.append}
        self.streams = ['catalog', 'lexicon', 'restrictions', 'observations']
        if self.experiments is not None:
            self.streams.append('experiments')
            self.commands['experiment'] = self.experiments.update

    def manage(self, action, seating_sheet_form):
        viewing_endpoint = self.commands.get(action)
        if viewing_endpoint is None:
            raise Problem('operation_missing', action, 404)
        with self.ledger.transaction(writing=True) as archive_register_transaction:
            return viewing_endpoint(archive_register_transaction, as_object(seating_sheet_form, 'administrative document'))

    def editions(self):
        with self.ledger.transaction() as archive_register_transaction:
            now = self.clock()
            return {visit_name: {'active': archive_register_transaction.edition(visit_name, at=now).marker, 'head': archive_register_transaction.edition(visit_name).marker}
                    for visit_name in self.streams}

    def _live(self, archive_register_transaction, now):
        live = {visit_name: archive_register_transaction.edition(visit_name, at=now).marker for visit_name in self.streams}
        return live | {'settings': fingerprint(self.settings)}

    def _request(self, seating_sheet_form, now):
        archive_register_data = as_object(seating_sheet_form, 'query')
        entry_cap_permitted = {'text', 'scope', 'request_id', 'subject', 'at', 'amount', 'limit', 'district', 'category',
                   'party_size', 'from_request', 'experiment'}
        unknown = sorted(archive_register_data.keys() - entry_cap_permitted)
        if unknown:
            raise Problem('unrecognized_query_field', ', '.join(unknown))
        reservation_result = {visit_name: key(archive_register_data[visit_name], visit_name) for visit_name in ('scope', 'district', 'category', 'from_request', 'experiment') if visit_name in archive_register_data}
        reservation_result['request_id'] = key(archive_register_data.get('request_id'), 'request_id')
        reservation_result['subject'] = key(archive_register_data.get('subject', reservation_result['request_id']), 'subject')
        reservation_result['text'] = key(archive_register_data.get('text'), 'text', 420)
        reservation_result['limit'] = whole(archive_register_data.get('limit', 4), 'limit', 1, self.settings['display_limit'])
        reservation_result['amount'] = whole(archive_register_data.get('amount', 1), 'amount', 1, self.settings['max_request'])
        if 'party_size' in archive_register_data:
            reservation_result['party_size'] = number(archive_register_data['party_size'], 'party_size')
        if 'at' in archive_register_data:
            reservation_result['at'] = whole(archive_register_data['at'], 'at', high=now)
        return reservation_result

    def search(self, seating_sheet_form, attendant):
        attendant = key(attendant, 'actor')
        with self.ledger.transaction(writing=True) as archive_register_transaction:
            now = self.clock()
            tour_request = self._request(seating_sheet_form, now)
            digest = self.receipts.request_key(tour_request)
            tour_request.setdefault('at', now)
            live = self._live(archive_register_transaction, now)
            existing = self.receipts.cached(archive_register_transaction, attendant, tour_request['request_id'], digest, live)
            if existing is not None:
                return self.receipts.recheck(archive_register_transaction, existing, attendant, now, self.catalog, self.policies)
            return self.execute(archive_register_transaction, attendant, tour_request, now, live, digest)

    def candidates_at(self, archive_register_transaction, tour_request_demand, as_of, now):
        archive_register_version, visit_entries = self.catalog.at(archive_register_transaction, as_of)
        if as_of != now:
            # Grant history is usable only when the principal still has access.
            permitted = self.policies.covers(archive_register_transaction, tour_request_demand.actor, visit_entries, now)
            visit_entries = tuple(item for item in visit_entries if item.reservation_code in permitted)
            if self.settings['citations']:
                season_current = {item.reservation_code: item for item in self.catalog.at(archive_register_transaction, now)[1]}
                visit_entries = tuple(item for item in visit_entries if season_current.get(item.reservation_code) == item)
        return archive_register_version, visit_entries

    def execute(self, archive_register_transaction, attendant, tour_request, now, live, digest):
        at = tour_request['at']
        archive_register_history = ()
        if 'from_request' in tour_request:
            earlier = self.receipts.retrieve(archive_register_transaction, attendant, tour_request['from_request'], live)
            if earlier['as_of'] > at or earlier['subject'] != tour_request['subject']:
                raise Problem('invalid_conversation', 'prior turn belongs to another subject or later time', 409)
            self.receipts.recheck(archive_register_transaction, earlier, attendant, now, self.catalog, self.policies)
            archive_register_history = earlier['context_terms']
        words = self.rewrite.prepare(archive_register_transaction, tour_request, at, archive_register_history)
        tour_request_demand = VisitorWindowsDemand.read(tour_request, attendant)
        catalog_version, visit_entries = self.candidates_at(archive_register_transaction, tour_request_demand, at, now)
        guarded = self.policies.apply(archive_register_transaction, visit_entries, words, tour_request_demand, at)
        ancestry = {'catalog': catalog_version, 'lexicon': words.edition, 'restrictions': guarded.edition}
        visit_hits = self.finder.search(words, guarded.accepted, ancestry)
        names = {visit_candidate.reservation_code for visit_candidate in visit_hits.matches}
        matched_entries = tuple(visit for visit in guarded.accepted if visit.reservation_code in names)
        ancestry['observations'], wait_profile_signals = self.features.at(archive_register_transaction, matched_entries, at)
        season_current, confirmation_audit = self.receipts.confirmations(archive_register_transaction, attendant, tour_request['subject'], at,
                                                                         self.catalog, catalog_version['generation'])
        control = self.experiments.assignment(archive_register_transaction, tour_request, tour_request_demand, at, now) if self.experiments is not None else None
        seating_sheet_selection = self.decider.choose(matched_entries, visit_hits.matches, wait_profile_signals, words, tour_request_demand, tour_request, at, season_current, control)
        if self.experiments is not None and seating_sheet_selection.lines:
            ancestry['experiments'] = live['experiments']
            self.experiments.log_display(archive_register_transaction, control, seating_sheet_selection.details['routing'], now)
        seating_sheet_selection.details['confirmations'] = confirmation_audit
        seating_sheet_selection.details['signal_summary'] = selection_counts(wait_profile_signals)
        seating_sheet_selection.details['signal_freshness'] = freshness(wait_profile_signals,self.settings['feature_ttl'])
        binding = WaitlistPacketBinding(ancestry, live, visit_hits.context_key)
        return self.receipts.write(archive_register_transaction, attendant, tour_request, digest, words, visit_hits, guarded, seating_sheet_selection, binding)

    def receipt(self, attendant, request_id):
        with self.ledger.transaction() as archive_register_transaction:
            now = self.clock()
            reservation_result = self.receipts.retrieve(archive_register_transaction, attendant, key(request_id, 'request_id'), self._live(archive_register_transaction, now))
            return self.receipts.recheck(archive_register_transaction, reservation_result, attendant, now, self.catalog, self.policies)

    def feedback(self, attendant, seating_sheet_form):
        with self.ledger.transaction(writing=True) as archive_register_transaction:
            now = self.clock()
            return self.receipts.feedback(archive_register_transaction, attendant, seating_sheet_form, now, self._live(archive_register_transaction, now),
                                          lambda reservation_result: self.receipts.recheck(archive_register_transaction, reservation_result, attendant, now, self.catalog, self.policies))
