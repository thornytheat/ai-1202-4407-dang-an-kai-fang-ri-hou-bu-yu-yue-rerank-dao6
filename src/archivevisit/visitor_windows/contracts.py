from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole


@dataclass(frozen=True)
class VisitorWindowsGate:
    selector: str
    subject: str
    kind: str
    bookings_open: int
    bookings_close: int
    reason: str

    @classmethod
    def read(cls, raw):
        archive_register_row = as_object(raw, 'restriction')
        selector = archive_register_row.get('selector')
        kind = archive_register_row.get('kind')
        if selector not in ('identifier', 'source', 'district', 'category', 'audience'):
            raise Problem('unknown_selector', 'restriction selector is not recognized')
        if (kind not in ('suspend', 'allow') or (selector == 'audience') != (kind == 'allow')):
            raise Problem('unknown_rule', 'allow rules require audience and suspension requires a catalog selector')
        opens = whole(archive_register_row.get('opens'), 'opens')
        closes = whole(archive_register_row.get('closes'), 'closes')
        if opens >= closes:
            raise Problem('invalid_window', 'restriction must have a positive interval')
        return cls(selector, key(archive_register_row.get('subject'), 'subject'), kind, opens, closes,
                   key(archive_register_row.get('reason'), 'reason'))


@dataclass(frozen=True)
class VisitorWindowsDemand:
    archive_branch: str | None
    collection_theme: str | None
    amount: int
    visitor_limit: float | None
    actor: str

    @classmethod
    def read(cls, raw, attendant):
        district = key(raw['district'], 'district') if 'district' in raw else None
        category = key(raw['category'], 'category') if 'category' in raw else None
        amount = whole(raw.get('amount', 1), 'amount', 1, 100_000)
        measure = number(raw['party_size'], 'party_size') if 'party_size' in raw else None
        return cls(district, category, amount, measure, attendant)


@dataclass(frozen=True)
class VisitorWindowsReview:
    accepted: tuple
    reasons: dict[str, int]
    edition: dict
