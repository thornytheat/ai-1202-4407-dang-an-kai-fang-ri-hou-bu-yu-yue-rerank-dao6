from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, restore_heads, visible_entries


class ReservationRoundsCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, archive_register_transaction, seating_sheet_form):
        visit_ref = key(seating_sheet_form.get('draft'),'draft')
        parent = whole(seating_sheet_form.get('expected_generation'),'expected_generation')
        entry_cap_target = archive_register_transaction.edition('catalog',generation=parent)
        if entry_cap_target.generation != parent:
            raise Problem('unknown_generation',str(parent),404)
        ledger = archive_register_transaction.edition('catalog').generation
        if parent != ledger and archive_register_transaction.sql.execute('SELECT draft_id FROM drafts WHERE draft_id=?',(visit_ref,)).fetchone() is None:
            raise Problem('stale_generation',f'catalog head is {ledger}',409)
        stored, faults, members = consolidate(seating_sheet_form.get('changes'),entry_cap_target.value or {})
        review = {'updates':members,'snapshot':stored,'refused':faults}
        archive_register_transaction.draft(visit_ref,parent,review)
        return {'base':parent,'draft':visit_ref,'updated':members,'rejected':faults}

    def publish(self, archive_register_transaction, seating_sheet_form):
        visit_reference = key(seating_sheet_form.get('draft'), 'draft')
        effective = whole(seating_sheet_form.get('effective_at'), 'effective_at')
        base, draft, published = archive_register_transaction.prepared(visit_reference)
        if published is not None:
            archive_register_edition = archive_register_transaction.edition('catalog', generation=published)
            if effective != archive_register_edition.starts:
                raise Problem('publication_conflict', visit_reference, 409)
            return {'draft': visit_reference, 'edition': archive_register_edition.marker}
        if not draft['updates']:
            raise Problem('no_catalog_changes', 'the draft has no publishable changes', 409)
        reservation_result = archive_register_transaction.append('catalog', base, effective, draft['snapshot'])
        archive_register_transaction.mark_promoted(visit_reference, reservation_result.generation)
        return {'draft': visit_reference, 'edition': reservation_result.marker}

    def restore(self, archive_register_transaction, seating_sheet_form):
        desired = whole(seating_sheet_form.get('target_generation'), 'target_generation', 1)
        baseline = archive_register_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        latest = archive_register_transaction.edition('catalog')
        head = restore_heads(baseline.value, latest.value)
        archive_register_edition = archive_register_transaction.append('catalog', seating_sheet_form.get('expected_generation'), seating_sheet_form.get('effective_at'), head)
        return {'restored_from': desired, 'edition': archive_register_edition.marker}

    def at(self, archive_register_transaction, at):
        archive_register_version = archive_register_transaction.edition('catalog', at=at)
        return archive_register_version.marker, self.snapshots.load(archive_register_version)

    def instance_generations(self, archive_register_transaction, identifiers, generation):
        # Birth generation of each identifier's uninterrupted presence: a withdraw
        # starts a new session instance, an upsert (even a rewritten detail) does not.
        births = {}
        pending = set(identifiers)
        for serial in range(generation, -1, -1):
            if not pending:
                break
            snapshot = archive_register_transaction.edition('catalog', generation=serial).value or {}
            for identifier in tuple(pending):
                state = snapshot.get(identifier)
                if state is None or state.get('entry') is None:
                    pending.discard(identifier)
                    if serial < generation:
                        births[identifier] = serial + 1
        return births
