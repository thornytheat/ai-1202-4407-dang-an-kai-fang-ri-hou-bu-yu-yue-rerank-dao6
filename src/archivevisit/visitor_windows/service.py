from dataclasses import asdict
from itertools import groupby

from ..storage import Problem, many
from .contracts import VisitorWindowsGate, VisitorWindowsReview
from .eligibility import prefilter


def compiled_gates(archive_register_rows):
    warnings = []
    parsed = []
    for position, archive_register_row in enumerate(many(archive_register_rows, 'rules'), 1):
        try:
            gate = VisitorWindowsGate.read(archive_register_row)
            if gate.kind == 'allow':
                parts = gate.subject.split(':')
                if len(parts) != 2 or not all(parts) or parts[0] == 'reader':
                    raise Problem('invalid_grant', 'grant subject must be principal:role')
            parsed.append(gate)
        except Problem as error:
            warnings.append({'row': position, 'reason': error.code})
    ordered = sorted(parsed, key=lambda rule: (rule.selector, rule.subject, rule.kind, rule.reason, rule.bookings_open, rule.bookings_close))
    compiled = []
    for archive_register_row in ordered:
        signature = (archive_register_row.selector,archive_register_row.subject,archive_register_row.kind,archive_register_row.reason)
        if compiled:
            prior = compiled[-1]
            archive_register_previous = (prior.selector,prior.subject,prior.kind,prior.reason)
            if archive_register_previous == signature and prior.bookings_close >= archive_register_row.bookings_open:
                compiled[-1] = VisitorWindowsGate(*signature[:2], signature[2], prior.bookings_open, max(prior.bookings_close,archive_register_row.bookings_close), signature[-1])
                continue
        compiled.append(archive_register_row)
    return compiled, warnings



class VisitorWindowsRestrictions:
    def __init__(self, settings):
        self.settings = settings

    def update(self, archive_register_transaction, seating_sheet_form):
        rules = seating_sheet_form.get('rules')
        parsed, seating_sheet_rejects = compiled_gates(rules)
        # An invalid replacement must never silently drop an active closure or ACL.
        if seating_sheet_rejects:
            raise Problem('invalid_restrictions', f'invalid policy rows: {seating_sheet_rejects}')
        archive_register_edition = archive_register_transaction.append('restrictions', seating_sheet_form.get('expected_generation'), seating_sheet_form.get('effective_at'),
                            [asdict(gate) for gate in parsed])
        return {'edition': archive_register_edition.marker, 'rules': len(parsed), 'rejected': seating_sheet_rejects}

    def apply(self, archive_register_transaction, visit_entries, tour_request_terms, tour_request_demand, at):
        archive_register_edition = archive_register_transaction.edition('restrictions', at=at)
        gates = tuple(VisitorWindowsGate(**rule) for rule in archive_register_edition.value or ())
        seating_sheet_issued, seating_sheet_rejects = prefilter(visit_entries, gates, tour_request_terms, tour_request_demand, at, self.settings)
        return VisitorWindowsReview(seating_sheet_issued, seating_sheet_rejects, archive_register_edition.marker)

    def covers(self, archive_register_transaction, attendant_principal, visit_entries, at):
        from .eligibility import active_policy, blocked

        stored = archive_register_transaction.edition('restrictions', at=at)
        grants, suspended = active_policy(tuple(VisitorWindowsGate(**archive_register_row) for archive_register_row in stored.value or ()), at, attendant_principal)
        return {visit.reservation_code for visit in visit_entries if visit.bookings_open <= at < visit.bookings_close and
                grants.intersection(visit.visitor_groups) and not blocked(visit, suspended)}
