from dataclasses import dataclass, field


@dataclass(frozen=True)
class BranchBalancingCandidate:
    entry: object
    match: object
    feature: object

    @property
    def reservation_code(self):
        return self.entry.reservation_code


@dataclass(frozen=True)
class BranchBalancingLine:
    candidate: BranchBalancingCandidate
    quantity: int
    reason: str

    def describe(self):
        visit_record = self.candidate.entry
        return {'identifier': visit_record.reservation_code, 'title': visit_record.opening_title, 'source': visit_record.source,
                'district': visit_record.archive_branch, 'category': visit_record.collection_theme, 'quantity': self.quantity,
                'reason': self.reason, 'capacity': visit_record.remaining_seats, 'party_size': visit_record.visitor_limit,
                'until': visit_record.bookings_close, 'signals': self.candidate.feature.describe(),
                'retrieval': self.candidate.match.describe()}


@dataclass(frozen=True)
class BranchBalancingDecision:
    lines: tuple[BranchBalancingLine, ...] = ()
    status: str = 'no_match'
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'reason_counts': self.reasons, **self.details}


@dataclass(frozen=True)
class BranchBalancingDecisionInput:
    query: object
    demand: object
    at: int
    limit: int
    subject: str
    as_of_receipt: str
    events: tuple[dict, ...]
    control: dict
