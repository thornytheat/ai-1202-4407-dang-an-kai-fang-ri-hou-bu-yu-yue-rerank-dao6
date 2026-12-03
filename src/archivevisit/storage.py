from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


class Problem(ValueError):
    def __init__(self, code, waiting_room_detail, season_status=422):
        super().__init__(waiting_room_detail)
        self.code = code
        self.status = season_status


def as_object(wait_profile_value, what):
    if not isinstance(wait_profile_value, dict):
        raise Problem('object_required', f'{what} must be an object')
    return wait_profile_value


def key(wait_profile_value, visit_name, bound=120):
    if not isinstance(wait_profile_value, str) or not wait_profile_value.strip() or len(wait_profile_value) > bound:
        raise Problem('invalid_text', f'{visit_name} must be a non-empty string of at most {bound} characters')
    return wait_profile_value.strip()


def whole(wait_profile_value, visit_name, low=0, high=9_007_199_254_740_991):
    if type(wait_profile_value) is not int or not low <= wait_profile_value <= high:
        raise Problem('invalid_integer', f'{visit_name} must be an integer between {low} and {high}')
    return wait_profile_value


def number(wait_profile_value, visit_name, minimum=0.0, maximum=1e9):
    if type(wait_profile_value) not in (float, int) or not minimum <= wait_profile_value <= maximum:
        raise Problem('invalid_number', f'{visit_name} must be a finite number between {minimum} and {maximum}')
    return float(wait_profile_value)


def many(wait_profile_value, visit_name, bound=3000):
    if not isinstance(wait_profile_value, list) or len(wait_profile_value) > bound:
        raise Problem('invalid_list', f'{visit_name} must be an array of at most {bound} entries')
    return wait_profile_value


def encoded(wait_profile_value):
    return json.dumps(wait_profile_value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(wait_profile_value):
    return sha256(encoded(wait_profile_value).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Edition:
    stream: str
    generation: int
    starts: int
    digest: str
    value: object

    @property
    def marker(self):
        return {'generation': self.generation, 'starts': self.starts, 'digest': self.digest}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS edition_content (content_key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS edition_clock (
    name TEXT NOT NULL, serial INTEGER NOT NULL, valid_from INTEGER NOT NULL,
    content_key TEXT NOT NULL REFERENCES edition_content(content_key), PRIMARY KEY(name, serial)
);
CREATE INDEX IF NOT EXISTS clock_as_of ON edition_clock(name, valid_from DESC, serial DESC);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, base INTEGER NOT NULL, body TEXT NOT NULL,
    promoted INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, PRIMARY KEY(principal, request_id)
);
CREATE TABLE IF NOT EXISTS actions (
    principal TEXT NOT NULL, action_id TEXT NOT NULL, request_id TEXT NOT NULL,
    item_id TEXT NOT NULL, kind TEXT NOT NULL, happened INTEGER NOT NULL, extra TEXT NOT NULL,
    PRIMARY KEY(principal, action_id)
);
CREATE INDEX IF NOT EXISTS actions_item ON actions(item_id, kind, happened);
CREATE TABLE IF NOT EXISTS corrections (
    principal TEXT NOT NULL, target TEXT NOT NULL, action_id TEXT NOT NULL,
    happened INTEGER NOT NULL, PRIMARY KEY(principal, target)
);
'''


class VisitLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def transaction(self, writing=False):
        connection = self._connect()
        try:
            connection.execute('BEGIN IMMEDIATE' if writing else 'BEGIN')
            yield VisitJournal(connection)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()


class VisitJournal:
    def __init__(self, sql):
        self.sql = sql

    def edition(self, stream, *, at=None, generation=None):
        expressions = ['clock.name=?']
        args = [stream]
        if generation is not None:
            expressions.append('clock.serial=?')
            args.append(generation)
        elif at is not None:
            expressions.append('clock.valid_from<=?')
            args.append(at)
        tour_request_terms = ('SELECT clock.serial, clock.valid_from, clock.content_key, body.value '
                 'FROM edition_clock clock JOIN edition_content body USING(content_key) WHERE '
                 + ' AND '.join(expressions) + ' ORDER BY clock.valid_from DESC, clock.serial DESC LIMIT 1')
        reservation_result = self.sql.execute(tour_request_terms,args).fetchone()
        return Edition(stream,0,0,fingerprint(None),None) if reservation_result is None else Edition(
            stream,reservation_result[0],reservation_result[1],reservation_result[2],json.loads(reservation_result[3]))


    def append(self, stream, expected, effective, wait_profile_value):
        requested = whole(expected, 'expected_generation')
        boundary = whole(effective, 'effective_at')
        archive_register_previous = self.edition(stream)
        if archive_register_previous.generation != requested:
            raise Problem('stale_generation', f'{stream} head is {archive_register_previous.generation}', 409)
        if boundary < archive_register_previous.starts:
            raise Problem('regressed_effective_time', f'{stream} starts at {archive_register_previous.starts}', 409)
        raw = encoded(wait_profile_value)
        visit_reference = sha256(raw.encode()).hexdigest()
        if (boundary,visit_reference) == (archive_register_previous.starts,archive_register_previous.digest):
            return archive_register_previous
        self.sql.execute('INSERT OR IGNORE INTO edition_content (content_key,value) VALUES (?,?)',(visit_reference,raw))
        cursor = self.sql.execute('INSERT INTO edition_clock VALUES (?,?,?,?) RETURNING serial,valid_from,content_key',
                                  (stream,requested+1,boundary,visit_reference)).fetchone()
        return Edition(stream,cursor[0],cursor[1],cursor[2],wait_profile_value)

    def draft(self, visit_reference, base, wait_profile_value):
        written = self.sql.execute('INSERT INTO drafts(draft_id,base,body) VALUES (?,?,?) '
            'ON CONFLICT(draft_id) DO UPDATE SET base=excluded.base WHERE base=excluded.base AND body=excluded.body '
            'RETURNING draft_id', (visit_reference,base,encoded(wait_profile_value))).fetchone()
        if written is None:
            raise Problem('draft_conflict',visit_reference,409)

    def prepared(self, visit_reference):
        archive_register_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (visit_reference,)).fetchone()
        if archive_register_row is None:
            raise Problem('draft_missing', visit_reference, 404)
        return archive_register_row['base'], json.loads(archive_register_row['body']), archive_register_row['promoted']

    def mark_promoted(self, visit_reference, archive_register_version):
        self.sql.execute('UPDATE drafts SET promoted=? WHERE draft_id=?', (archive_register_version, visit_reference))

    def receipt(self, attendant_principal, request_id):
        statement = 'SELECT result,request_digest FROM receipts WHERE request_id=:id AND principal=:reader'
        content = self.sql.execute(statement,{'id':request_id,'reader':attendant_principal}).fetchone()
        return (content['request_digest'],json.loads(content['result'])) if content else None


    def save_receipt(self, attendant_principal, request_id, digest, reservation_result):
        seating_sheet_payload = encoded(reservation_result)
        self.sql.execute('INSERT INTO receipts(result,request_digest,request_id,principal) VALUES (?,?,?,?)',
                         [seating_sheet_payload,digest,request_id,attendant_principal])


    def action(self, attendant_principal, action_id):
        statement = 'SELECT * FROM actions WHERE action_id=:id AND principal=:reader'
        visit = self.sql.execute(statement,{'id':action_id,'reader':attendant_principal}).fetchone()
        return {field:visit[field] for field in visit.keys()} if visit else None


    def save_action(self, attendant_principal, action_id, request_id, item_id, kind, happened, extra):
        statement = 'INSERT INTO actions(extra,happened,kind,item_id,request_id,action_id,principal) VALUES (?,?,?,?,?,?,?)'
        self.sql.execute(statement,[encoded(extra),happened,kind,item_id,request_id,action_id,attendant_principal])


    def acknowledgements(self, attendant_principal, kind, item_id, at):
        statement = ('SELECT action_id,extra FROM actions WHERE principal=:reader AND kind=:kind AND item_id=:item '
                     'AND happened<=:at ORDER BY happened DESC,rowid DESC')
        rows = self.sql.execute(statement,{'reader':attendant_principal,'kind':kind,'item':item_id,'at':at})
        return [{'action_id':visit['action_id'],'extra':json.loads(visit['extra'])} for visit in rows]


    def corrected(self, attendant_principal, target):
        statement = 'SELECT 1 FROM corrections WHERE principal=? AND target=?'
        return self.sql.execute(statement,(attendant_principal,target)).fetchone() is not None


    def save_correction(self, attendant_principal, target, action_id, happened):
        statement = 'INSERT INTO corrections(principal,target,action_id,happened) VALUES (?,?,?,?)'
        try:
            self.sql.execute(statement,(attendant_principal,target,action_id,happened))
        except sqlite3.IntegrityError:
            raise Problem('correction_conflict', target, 409) from None
