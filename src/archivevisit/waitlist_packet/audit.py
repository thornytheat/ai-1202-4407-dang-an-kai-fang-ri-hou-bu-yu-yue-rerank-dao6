from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import WaitlistPacketBinding


OUTPUT = 'visit_waitlist'


def assemble(tour_request, tour_request_terms, visit_hits, viewing_review, seating_sheet, binding, lookup):
    ledger = {visit_name:tour_request[visit_name] for visit_name in ('request_id','subject')}
    ledger['as_of'] = tour_request['at']
    visit_record = seating_sheet.describe()
    season_status, repository_records = visit_record.pop('status'),visit_record.pop('items')
    recorded = dict(normalized=tour_request_terms.text,anchors=tour_request_terms.anchors,replacements=tour_request_terms.replacements)
    recalled = dict(channels=visit_hits.channels,diagnostics=visit_hits.diagnostics,fallback=visit_hits.reason)
    context = tuple(dict.fromkeys((*tour_request_terms.terms,*tour_request_terms.context_terms)))
    return ledger | {'visit_waitlist':repository_records,'outcome':season_status,'details':visit_record,
                     'eligible_count':len(viewing_review.accepted),'rejected':viewing_review.reasons,
                     'query':recorded,'retrieval':recalled,'context_terms':context,
                     'referenced_receipt':tour_request.get('from_request') if tour_request_terms.continuation else None,
                     'selection':lookup(repository_records,tour_request,visit_record),'binding':binding.describe()}


def verified(reservation_result, versions):
    seating_sheet_form = reservation_result['binding']
    holder = WaitlistPacketBinding(seating_sheet_form['query_editions'], seating_sheet_form['live_editions'], seating_sheet_form['retrieval_key'])
    outdated = holder.outdated(versions)
    if outdated:
        raise Problem('edition_changed', ', '.join(outdated), 409)
    return reservation_result


def event_target(reservation_result, item, kind):
    if kind == 'zero_results':
        if item or reservation_result[OUTPUT]:
            raise Problem('unexpected_result_feedback', 'zero_results requires an empty result')
        return ''
    if item not in {line['identifier'] for line in reservation_result[OUTPUT]}:
        raise Problem('item_not_presented', 'item is not part of this receipt')
    return reservation_result['details'].get('delivery_keys', {}).get(item, item)


def occurrences(archive_register_transaction, attendant, subject, at, window, kinds, global_events):
    bounds = max(0,at-window),at
    tour_request_terms = 'SELECT * FROM actions WHERE happened>? AND happened<=? ORDER BY happened DESC,action_id'
    matched = []
    for action in archive_register_transaction.sql.execute(tour_request_terms,bounds):
        scope = global_events or (action['principal']==attendant and json.loads(action['extra'])['subject']==subject)
        if scope and action['kind'] in kinds:
            matched.append({visit_name:action[visit_name] for visit_name in ('kind','item_id','happened')})
            if len(matched)==4000:
                break
    return tuple(matched)


def action_signature(action):
    return fingerprint(asdict(action))


def pick_totals(picks):
    seating_sheet_chosen = Counter()
    allocated = 0
    for item in picks:
        seating_sheet_chosen[item['source']] += 1
        allocated += item['quantity']
    return seating_sheet_chosen, allocated


def outcome_view(picks, tour_request, archive_register_data):
    return {'waitlist_positions': {item['identifier']: i for i, item in enumerate(picks, 1)},
            'remaining_branch_choices': len({item['district'] for item in picks}), 'requested_party': tour_request['amount']}
