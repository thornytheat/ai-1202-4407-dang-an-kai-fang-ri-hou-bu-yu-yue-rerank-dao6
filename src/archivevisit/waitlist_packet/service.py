import json

from ..storage import Problem, encoded, fingerprint
from .audit import action_signature, assemble, event_target, fold_confirmations, occurrences, outcome_view, resolve_confirmation, verified
from .contracts import CONFIRM, CORRECT, WaitlistPacketAction


class WaitlistPacketReceipts:
    def __init__(self, settings):
        self.settings = settings

    def request_key(self, tour_request):
        # An omitted time stays absent from the retry signature.
        return fingerprint(tour_request)

    def cached(self, archive_register_transaction, attendant, request_id, digest, editions):
        archive_register_previous = archive_register_transaction.receipt(attendant, request_id)
        if archive_register_previous is None:
            return None
        token, reservation_result = archive_register_previous
        if digest != token:
            raise Problem('request_conflict', 'same request_id with different parameters', 409)
        return verified(reservation_result, editions)

    def retrieve(self, archive_register_transaction, attendant, request_id, editions):
        stored = archive_register_transaction.receipt(attendant, request_id)
        if stored is None:
            raise Problem('receipt_missing', 'no receipt for the current reader', 404)
        return verified(stored[1], editions)

    def write(self, archive_register_transaction, attendant, tour_request, digest, tour_request_terms, visit_hits, viewing_review, seating_sheet, binding):
        reservation_result = assemble(tour_request, tour_request_terms, visit_hits, viewing_review, seating_sheet, binding, outcome_view)
        archive_register_transaction.save_receipt(attendant, tour_request['request_id'], digest, reservation_result)
        return json.loads(encoded(reservation_result))

    def recheck(self, archive_register_transaction, reservation_result, attendant, now, archive_register, viewing_constraints):
        saved = {line['identifier'] for line in reservation_result['visit_waitlist']}
        if not saved:
            return reservation_result
        generation = reservation_result['binding']['query_editions']['catalog']['generation']
        published, current_entries = archive_register.at(archive_register_transaction, now)
        if generation != published['generation'] and not self.settings['citations']:
            current_entries = archive_register.at(archive_register_transaction, reservation_result['as_of'])[1]
        targets = tuple(visit for visit in current_entries if visit.reservation_code in saved)
        entry_cap_permitted = viewing_constraints.covers(archive_register_transaction, attendant, targets, now)
        if saved != entry_cap_permitted:
            raise Problem('eligibility_changed', 'cited or selected entries are no longer available', 409)
        return reservation_result

    def history(self, archive_register_transaction, attendant, subject, at):
        return occurrences(archive_register_transaction, attendant, subject, at, self.settings['event_horizon'], self.settings['actions'],
                           self.settings['shared_history'])

    def confirmations(self, archive_register_transaction, attendant, subject, at, catalog, generation):
        active, disregarded = fold_confirmations(self.history(archive_register_transaction, attendant, subject, at))
        births = catalog.instance_generations(archive_register_transaction, [event['item_id'] for event in active], generation)
        applied = []
        for event in active:
            birth = births.get(event['item_id'])
            seen = event.get('catalog_generation')
            if seen is None:
                disregarded.append(event | {'reason': 'session_unverified'})
            elif birth is None:
                disregarded.append(event | {'reason': 'session_withdrawn'})
            elif seen < birth:
                # Withdrawn and later republished: the new session must not inherit the old confirmation.
                disregarded.append(event | {'reason': 'session_reopened'})
            else:
                applied.append(event)
        def describe(event):
            view = {'action_id': event['action_id'], 'item_id': event['item_id'], 'happened': event['happened']}
            if 'reason' in event:
                view['reason'] = event['reason']
            return view
        ordered = lambda group: sorted(group, key=lambda event: (event['happened'], event['record_sequence']))
        audit = {'applied': [describe(event) for event in ordered(applied)],
                 'disregarded': [describe(event) for event in ordered(disregarded)]}
        return applied, audit

    def feedback(self, archive_register_transaction, attendant, raw, time, editions, recheck):
        action = WaitlistPacketAction.read(raw)
        if self.settings['shared_history'] and attendant not in self.settings['feedback_authorities']:
            raise Problem('feedback_authority_required', 'shared attendance requires staff', 403)
        if action.kind not in self.settings['actions']:
            raise Problem('unknown_feedback', action.kind)
        signature = action_signature(action)
        archive_register_previous = archive_register_transaction.action(attendant, action.action_id)
        if archive_register_previous is not None:
            if json.loads(archive_register_previous['extra'])['signature'] != signature:
                raise Problem('action_conflict', action.action_id, 409)
            return {'action_id': action.action_id, 'recorded_at': archive_register_previous['happened'], 'duplicate': True}
        answer = recheck(self.retrieve(archive_register_transaction, attendant, action.request_id, editions))
        if time < answer['as_of']:
            raise Problem('early_feedback', 'feedback cannot precede the decision')
        entry_cap_target = event_target(answer, action.item_id, action.kind)
        routing = answer['details'].get('routing', {})
        extra = {'signature': signature, 'subject': answer['subject'], 'note': action.note,
                 'variant': routing.get('variant'), 'experiment': routing.get('name')}
        if action.kind == CONFIRM:
            # Bind the confirmation to the roster generation it was issued against.
            extra['catalog_generation'] = answer['binding']['query_editions']['catalog']['generation']
        elif action.kind == CORRECT:
            extra['corrects'] = resolve_confirmation(archive_register_transaction, attendant, answer['subject'], entry_cap_target, time)
            archive_register_transaction.save_correction(attendant, extra['corrects'], action.action_id, time)
        archive_register_transaction.save_action(attendant, action.action_id, action.request_id, entry_cap_target, action.kind, time, extra)
        return {'action_id': action.action_id, 'recorded_at': time, 'duplicate': False}
