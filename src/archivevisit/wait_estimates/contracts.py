from dataclasses import dataclass

from ..storage import Problem, as_object, key, number, whole

LABEL = 'wait_hours'
CURRENT = 'h'
LEGACY = 'min'


@dataclass(frozen=True)
class WaitEstimatesObservation:
    reservation_code: str
    sampled: int
    received: int
    schema: int
    unit: str
    value: float
    origin: str

    @classmethod
    def read(cls, raw):
        archive_register_row = as_object(raw, 'observation')
        if archive_register_row.get('field') != LABEL:
            raise Problem('unknown_feature', LABEL)
        sampled = whole(archive_register_row.get('sampled'), 'sampled')
        received = whole(archive_register_row.get('received'), 'received')
        if received < sampled:
            raise Problem('observation_clock_order', 'received before sampling')
        unit = key(archive_register_row.get('unit'), 'unit')
        schema = whole(archive_register_row.get('schema'), 'schema', 1, 100)
        wait_profile_value = number(archive_register_row.get('value'), 'value')
        return cls(key(archive_register_row.get('identifier'), 'identifier'), sampled, received,
                   schema, unit, wait_profile_value, key(archive_register_row.get('origin'), 'origin'))

    @property
    def unique_key(self):
        return self.reservation_code, self.sampled, self.received, self.schema, self.origin


@dataclass(frozen=True)
class WaitEstimatesFeature:
    value: float
    source: str
    age: int | None
    reason: str | None
    observations: tuple[tuple[str, int], ...] = ()

    def describe(self):
        return {'field': LABEL, 'value': self.value, 'unit': CURRENT, 'source': self.source,
                'age': self.age, 'reason': self.reason, 'observations': self.observations}
