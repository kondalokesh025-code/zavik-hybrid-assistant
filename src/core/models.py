from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta


@dataclass(frozen=True)
class User:
    id: str
    tenant_id: str
    employee_id: str
    name: str
    role: str
    department: str
    groups: frozenset[str]


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # Exclusive

    @property
    def bounds(self):
        # The sample importer stores its naive local-clock Excel timestamps as
        # BSON UTC. Use matching calendar boundaries for this demo only.
        return {
            "$gte": datetime.combine(self.start, time.min),
            "$lt": datetime.combine(self.end, time.min),
        }

    @property
    def label(self):
        last = self.end - timedelta(days=1)
        return self.start.isoformat() if last == self.start else f"{self.start} to {last}"


@dataclass(frozen=True)
class Plan:
    mode: str
    action: str
    period: Period | None = None
    sources: tuple[str, ...] = ()
    group: str | None = None
    clarification: str = ""
    route_reason: str = ""
    metrics: tuple[str, ...] = ()


@dataclass
class Evidence:
    label: str
    text: str
    source: str


@dataclass
class Answer:
    text: str
    route: str
    evidence: list[Evidence] = field(default_factory=list)
