from collections import Counter, defaultdict
from math import log1p

from ..visit_preferences.contracts import fold
from ..visit_preferences.service import token_values


def reversed_fields(visit_entries):
    archive_register_rows = []
    for seating_sheet_form in visit_entries:
        text = [*token_values(seating_sheet_form.visit_instructions), *token_values(seating_sheet_form.opening_title), *token_values(seating_sheet_form.opening_title)]
        for label in seating_sheet_form.reading_room_tags:
            text.extend(token_values(label))
        archive_register_rows.append((seating_sheet_form.reservation_code, Counter(text)))
    dictionary = defaultdict(dict)
    for docid, frequencies in archive_register_rows:
        for word, n in frequencies.items():
            dictionary[word][docid] = n
    return dictionary, {docid: frequencies.total() for docid, frequencies in archive_register_rows}


def lexical(postings, lengths, terms):
    from math import log

    volume = len(lengths)
    if not volume or not sum(lengths.values()):
        return {}
    center = sum(lengths.values()) / volume
    hits = defaultdict(float)
    for word in sorted(set(terms)):
        encountered = postings.get(word, {})
        rarity = log((volume + 1) / (len(encountered) + 0.5))
        for seating_sheet_form, frequency in encountered.items():
            pivot = 0.65 + 0.35 * lengths[seating_sheet_form] / center
            adjusted = frequency / pivot + .5
            hits[seating_sheet_form] += rarity * 2.2 * adjusted / (1.2 + adjusted)
    return hits


def fractions(postings, terms, identifiers):
    term_set = set(terms)
    if not term_set:
        return {}
    hits = Counter(visit_reference for word in term_set for visit_reference in postings.get(word, {}))
    return {visit_reference: hits[visit_reference] / len(term_set) for visit_reference in identifiers}


def fused(channels, entry_cap_permitted, base, limit):
    from .contracts import valid_scores

    ranks = defaultdict(dict)
    for channel, season_current in channels.items():
        season_current = valid_scores(season_current, entry_cap_permitted)
        archive_register_previous = None
        rank = 0
        for place, (visit_reference, wait_profile_value) in enumerate(sorted(season_current.items(), key=lambda pair: (-pair[1], pair[0])), 1):
            if wait_profile_value != archive_register_previous:
                rank = place
                archive_register_previous = wait_profile_value
            if rank > limit:
                break
            ranks[visit_reference][channel] = 1 / (base + rank)
    return ranks


def secondary(tour_request_terms, visit_entries, cue):
    tags = defaultdict(set)
    for visit in visit_entries:
        for phrase in (*visit.reading_room_tags, visit.collection_theme, visit.archive_branch):
            for token in set(token_values(phrase)):
                tags[token].add(visit.reservation_code)
    results = defaultdict(float)
    for wait_profile_value in cue:
        members = tags[wait_profile_value]
        if members:
            boost = log1p(len(visit_entries) / len(members))
            for visit_reference in members:
                results[visit_reference] += boost
    return results

from functools import lru_cache


@lru_cache(maxsize=8)
def prepared(visit_entries, edition_key):
    return reversed_fields(visit_entries)


def channel_counts(by_identifier, flags):
    totals = dict.fromkeys(flags, 0)
    for votes in by_identifier.values():
        for channel in votes:
            totals[channel] += 1
    return totals


def inspect(tour_request_terms, index, visit_ranked, documents):
    wanted = {item.reservation_code for item in visit_ranked}
    visible = [item for item in documents if item.reservation_code in wanted]
    places = Counter(room.archive_branch for room in visible)
    nearing = min((room.bookings_close for room in visible),default=None)
    return {'place_pool':dict(sorted(places.items())),'earliest_registration_close':nearing,
            'head_match':visit_ranked[0].reservation_code if visit_ranked else None}

def hit_spans(documents, visit_ranked, cue):
    # Show original title intervals without disclosing any text from hidden documents.
    from ..visit_preferences.service import tokenize

    by_ref = {archive_register_edition.reservation_code:archive_register_edition for archive_register_edition in documents}
    words = set(cue)
    reservation_result = {}
    for hit in visit_ranked:
        title = by_ref[hit.reservation_code].opening_title
        material = {}
        for occurrence in tokenize(title):
            if occurrence.text not in words:
                continue
            interval = occurrence.start, occurrence.end
            material[interval] = title[interval[0]:interval[1]]
            if len(material) == 8:
                break
        if material:
            reservation_result[hit.reservation_code] = [{'start':left,'end':right,'text':text}
                                      for (left,right),text in sorted(material.items())]
    return reservation_result
