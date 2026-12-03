from .history import freshness, partition_observations, reconcile, select, selection_counts


class WaitEstimatesObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, archive_register_transaction, seating_sheet_form):
        latest = archive_register_transaction.edition('observations')
        archive_register_rows, seating_sheet_rejects = reconcile(latest.value or (), seating_sheet_form.get('rows'))
        actual = archive_register_transaction.append('observations', seating_sheet_form.get('expected_generation'), seating_sheet_form.get('effective_at'), archive_register_rows)
        return {'edition': actual.marker, 'stored': len(archive_register_rows), 'rejected': seating_sheet_rejects}

    def at(self, archive_register_transaction, visit_entries, as_of):
        reading = archive_register_transaction.edition('observations',at=as_of)
        sources = partition_observations(reading,visit_entries)
        def evaluate(visit):
            return visit.reservation_code,select(sources[visit.reservation_code],as_of,visit.historical_wait_hours,self.settings)

        return reading.marker,dict(map(evaluate,visit_entries))
