from collections import defaultdict
from unicodedata import category

from .contracts import VisitPreferencesLexeme, fold


def tokenize(text):
    char_map = []
    begin = None
    for cursor, char in enumerate(text):
        if begin is None:
            begin = cursor
        if cursor + 1 < len(text) and (category(text[cursor+1]).startswith('M') or text[cursor+1] == '\u200d'):
            continue
        for item in fold(text[begin:cursor+1]):
            char_map.append(VisitPreferencesLexeme(item,begin,cursor+1))
        begin = None
    season_current = []
    repository_records = []
    for glyph in char_map:
        if glyph.text.isascii() and glyph.text.isalnum():
            season_current.append(glyph)
            continue
        if season_current:
            repository_records.append(VisitPreferencesLexeme(''.join(word.text for word in season_current),season_current[0].start,season_current[-1].end))
            season_current = []
        if glyph.text.isalnum() or category(glyph.text).startswith('S'):
            repository_records.append(glyph)
    if season_current:
        repository_records.append(VisitPreferencesLexeme(''.join(word.text for word in season_current),season_current[0].start,season_current[-1].end))
    return tuple(repository_records)


def token_values(text):
    return tuple(token.text for token in tokenize(text))


def match_table(tokens, rules):
    store = defaultdict(list)
    for rule in rules:
        terms = token_values(rule.source)
        if terms:
            store[terms[-1]].append((terms,rule))
    reservation_result = defaultdict(list)
    right_edge = len(tokens)
    labels = tuple(visit_record.text for visit_record in tokens)
    while right_edge:
        if right_edge == len(tokens) or tokens[right_edge-1].end <= tokens[right_edge].start:
            for words,related in store.get(labels[right_edge-1], ()):
                begin = right_edge - len(words)
                if begin >= 0 and words == labels[begin:right_edge] and (
                        begin == 0 or tokens[begin-1].end <= tokens[begin].start):
                    reservation_result[begin].append((right_edge,related))
        right_edge -= 1
    return reservation_result


def compile_rules(archive_register_rows):
    active = {}
    for rule in archive_register_rows:
        signature = (rule.scope, token_values(rule.source))
        old = active.get(signature)
        if old is None or (-rule.priority, rule.target, rule.source) < (-old.priority, old.target, old.source):
            active[signature] = rule
    return tuple(active[k] for k in sorted(active))


def rewrite_spans(tokens, rules):
    """Resolve legacy naming chains without changing immutable source coordinates."""
    table = match_table(tokens, rules)
    edges = {token_values(rule.source): rule.target for rule in rules}
    seating_sheet_chosen = []
    position = 0
    while position < len(tokens):
        visit_candidates = table.get(position, ())
        if not visit_candidates:
            position += 1
            continue
        end, alias = max(visit_candidates, key=lambda option: (option[1].priority, option[0], option[1].target))
        visit_name = alias.target
        visited = {token_values(alias.source): alias.source}
        while token_values(visit_name) in edges:
            canonical = token_values(visit_name)
            if canonical in visited:
                visit_name = min(visited[canonical], visit_name)
                break
            visited[canonical] = visit_name
            visit_name = edges[canonical]
        seating_sheet_chosen.append((tokens[position].start, tokens[end - 1].end, visit_name))
        position = end
    return seating_sheet_chosen
