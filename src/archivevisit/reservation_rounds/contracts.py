from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole

MEASURE = 'party_size'


def words(archive_register_row, field, default=None):
    supplied = archive_register_row.get(field, [] if default is None else default)
    return tuple(sorted({key(wait_profile_value, field) for wait_profile_value in many(supplied, field, 64)}))


@dataclass(frozen=True)
class ReservationRoundsEntry:
    reservation_code: str
    opening_title: str
    visit_instructions: str
    source: str
    archive_branch: str
    collection_theme: str
    reading_room_tags: tuple[str, ...]
    visitor_groups: tuple[str, ...]
    bookings_open: int
    bookings_close: int
    remaining_seats: int
    visitor_limit: float
    historical_wait_hours: float
    tour_quality: float
    room_state: tuple[str, ...]
    archive_team: str

    @classmethod
    def read(cls, raw):
        archive_register_row = as_object(raw, 'catalog entry')
        opens = whole(archive_register_row.get('opens'), 'opens')
        closes = whole(archive_register_row.get('closes'), 'closes')
        if closes <= opens:
            raise Problem('invalid_window', 'entry closes must be after opens')
        return cls(
            reservation_code=key(archive_register_row.get('identifier'), 'identifier'), opening_title=key(archive_register_row.get('title'), 'title', 240),
            visit_instructions=key(archive_register_row.get('detail'), 'detail', 3000), source=key(archive_register_row.get('source'), 'source'),
            archive_branch=key(archive_register_row.get('district'), 'district'), collection_theme=key(archive_register_row.get('category'), 'category'),
            reading_room_tags=words(archive_register_row, 'tags'), visitor_groups=words(archive_register_row, 'audience', ['public']),
            bookings_open=opens, bookings_close=closes, remaining_seats=whole(archive_register_row.get('capacity'), 'capacity', 0, 1_000_000),
            visitor_limit=number(archive_register_row.get(MEASURE), MEASURE), historical_wait_hours=number(archive_register_row.get('fallback'), 'fallback'),
            tour_quality=number(archive_register_row.get('quality'), 'quality', 0.0, 1.0), room_state=words(archive_register_row, 'flags'),
            archive_team=key(archive_register_row.get('partner', archive_register_row.get('source')), 'partner'),
        )

    @classmethod
    def from_snapshot(cls, archive_register_row):
        return cls(**(archive_register_row | {field: tuple(archive_register_row[field]) for field in ('reading_room_tags', 'visitor_groups', 'room_state')}))


@dataclass(frozen=True)
class ReservationRoundsChange:
    row: int
    reservation_code: str
    sequence: int
    entry: ReservationRoundsEntry | None
