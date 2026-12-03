from dataclasses import dataclass
import unicodedata

from ..storage import Problem, key, whole


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


@dataclass(frozen=True)
class VisitPreferencesLexeme:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class VisitPreferencesAlias:
    source: str
    target: str
    priority: int
    scope: str

    @classmethod
    def read(cls, seating_sheet_form):
        if not isinstance(seating_sheet_form, dict):
            raise Problem('invalid_alias', 'alias entries must be objects')
        source = ' '.join(fold(key(seating_sheet_form.get('source'), 'source')).split())
        entry_cap_target = ' '.join(fold(key(seating_sheet_form.get('target'), 'target')).split())
        if source == entry_cap_target:
            raise Problem('identity_alias', source)
        priority = whole(seating_sheet_form.get('priority', 0), 'priority', 0, 999)
        scope = key(seating_sheet_form.get('scope', '*'), 'scope')
        return cls(source, entry_cap_target, priority, scope)


@dataclass(frozen=True)
class VisitPreferencesInquiry:
    text: str
    terms: tuple[str, ...]
    context_terms: tuple[str, ...]
    anchors: tuple[str, ...]
    excluded: tuple[str, ...]
    replacements: tuple[tuple[int, int, str], ...]
    edition: dict
    continuation: bool = False
