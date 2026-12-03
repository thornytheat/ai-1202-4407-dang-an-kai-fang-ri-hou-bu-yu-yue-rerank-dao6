from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class SessionFinderMatch:
    reservation_code: str
    strengths: tuple[tuple[str, float], ...]
    relevance: float
    coverage: float

    def describe(self):
        return {'relevance': round(self.relevance, 8), 'coverage': round(self.coverage, 6),
                'channels': {visit_name: round(wait_profile_value, 6) for visit_name, wait_profile_value in self.strengths}}


@dataclass(frozen=True)
class SessionFinderRetrieval:
    matches: tuple[SessionFinderMatch, ...]
    context_key: str
    channels: dict[str, int]
    reason: str | None
    diagnostics: dict = field(default_factory=dict)


def valid_scores(scores, entry_cap_permitted):
    return {visit_reference: wait_profile_value for visit_reference, wait_profile_value in scores.items() if visit_reference in entry_cap_permitted
            and isfinite(wait_profile_value) and wait_profile_value > 0}
