from dataclasses import dataclass

from ..storage import Problem, as_object, key

CONFIRM = 'acknowledge'
CORRECT = 'correct'


@dataclass(frozen=True)
class WaitlistPacketAction:
    action_id: str
    request_id: str
    kind: str
    item_id: str
    note: str | None

    @classmethod
    def read(cls, seating_sheet_payload):
        archive_register_row = as_object(seating_sheet_payload, 'feedback')
        description = key(archive_register_row['note'], 'note', 400) if archive_register_row.get('note') else None
        kind = key(archive_register_row.get('kind'), 'kind')
        item = archive_register_row.get('item_id')
        return cls(key(archive_register_row.get('action_id'), 'action_id'), key(archive_register_row.get('request_id'), 'request_id'),
                   kind, key(item, 'item_id') if item is not None else '', description)


@dataclass(frozen=True)
class WaitlistPacketBinding:
    decision_versions: dict
    live_versions: dict
    retrieval_key: str

    def outdated(self, wait_profile_observed):
        return sorted(section for section, expected in self.live_versions.items() if wait_profile_observed.get(section) != expected)

    def describe(self):
        return {'query_editions': self.decision_versions, 'live_editions': self.live_versions,
                'retrieval_key': self.retrieval_key}
