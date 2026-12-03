from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import ReservationRoundsChange, ReservationRoundsEntry


def change_feed(archive_register_rows):
    accepted = defaultdict(list)
    seating_sheet_rejects = []
    for line, raw in enumerate(many(archive_register_rows, 'changes'), 1):
        try:
            archive_register_row = as_object(raw, 'change')
            visit_reference = key(archive_register_row.get('identifier'), 'identifier')
            operation = archive_register_row.get('operation')
            sequence = whole(archive_register_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            visit = ReservationRoundsEntry.read(archive_register_row) if operation == 'upsert' else None
            accepted[visit_reference].append(ReservationRoundsChange(line, visit_reference, sequence, visit))
        except Problem as error:
            seating_sheet_rejects.append({'row': line, 'reason': error.code})
    return accepted, seating_sheet_rejects


def consolidate(archive_register_rows, archive_register_previous):
    accepted, seating_sheet_rejects = change_feed(archive_register_rows)
    merged = {visit_reference: dict(state) for visit_reference, state in archive_register_previous.items()}
    applied = []
    for visit_reference, changes in sorted(accepted.items()):
        sequence = max(change.sequence for change in changes)
        latest = [change for change in changes if change.sequence == sequence]
        if any(change.entry != latest[0].entry for change in latest[1:]):
            seating_sheet_rejects.extend({'row': change.row, 'reason': 'conflicting_change'} for change in latest)
            continue
        winner = latest[0]
        next_version = {'sequence': sequence, 'entry': asdict(winner.entry) if winner.entry else None}
        old = merged.get(visit_reference)
        if old and sequence <= old['sequence']:
            same = ReservationRoundsEntry.from_snapshot(old['entry']) if old['entry'] is not None else None
            if sequence != old['sequence'] or same != winner.entry:
                seating_sheet_rejects.append({'row': winner.row, 'reason': 'stale_row_sequence'})
            continue
        merged[visit_reference] = next_version
        applied.append(visit_reference)
    return merged, sorted(seating_sheet_rejects, key=lambda rejection: rejection['row']), applied


def restore_heads(prior, latest):
    indexes = Counter({visit_ref: archive_register_row['sequence'] for visit_ref, archive_register_row in latest.items()})
    indexes |= Counter({visit_ref: archive_register_row['sequence'] for visit_ref, archive_register_row in prior.items()})
    return {visit_ref: dict(sequence=clock, entry=prior[visit_ref]['entry'] if visit_ref in prior else None)
            for visit_ref, clock in indexes.items()}


def visible_entries(archive_register_version):
    source = archive_register_version.value or {}
    return tuple(ReservationRoundsEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
