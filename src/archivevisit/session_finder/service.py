from ..storage import fingerprint
from .contracts import SessionFinderMatch, SessionFinderRetrieval
from .matching import channel_counts, fractions, fused, hit_spans, inspect, lexical, prepared, secondary


class SessionFinderFinder:
    def __init__(self, settings):
        self.settings = settings

    def search(self, tour_request_terms, visit_entries, versions):
        # The key describes the filtered index, not any hidden documents or other requests.
        cue = tuple(dict.fromkeys((*tour_request_terms.terms, *tour_request_terms.context_terms)))
        support = [visit.reservation_code for visit in visit_entries]
        context = fingerprint({'query': cue, 'index_inputs': versions, 'eligible': sorted(support)})
        if not visit_entries:
            return SessionFinderRetrieval((), context, {}, 'all_candidates_filtered')
        postings, lengths = prepared(tuple(visit_entries), fingerprint(versions))
        phrase = lexical(postings, lengths, cue)
        extra = secondary(tour_request_terms, visit_entries, cue)
        head = self.settings['per_channel']
        channels = {'terms': phrase, 'dispatch_tags': extra}
        if tour_request_terms.context_terms and not set(tour_request_terms.context_terms) <= set(tour_request_terms.terms):
            channels['prior_turn'] = lexical(postings, lengths, tour_request_terms.context_terms)
        return self.combine(channels, set(support), (postings,lengths), cue, context, head, tour_request_terms, visit_entries)

    def combine(self, channels, entry_cap_permitted, index, cue, context, head, tour_request_terms, visit_entries):
        archive_register_rows = fused(channels, entry_cap_permitted, self.settings['rrf_floor'], head)
        portion = fractions(index[0], cue, archive_register_rows)
        picks = []
        for visit_reference, values in archive_register_rows.items():
            relevance = sum(values[channel] * self.settings['weights'].get(channel, 1.0) for channel in values)
            picks.append(SessionFinderMatch(visit_reference, tuple(sorted(values.items())), relevance, portion.get(visit_reference, 0.0)))
        picks.sort(key=lambda item: (-item.relevance, -item.coverage, item.reservation_code))
        seating_sheet_issued = tuple(picks[:self.settings['candidate_limit']])
        counts = channel_counts(archive_register_rows, channels)
        return SessionFinderRetrieval(seating_sheet_issued, context, counts, None if seating_sheet_issued else 'no_relevant_terms',
                         inspect(tour_request_terms,index,seating_sheet_issued,visit_entries) | {'title_matches':hit_spans(visit_entries,seating_sheet_issued,cue)})
