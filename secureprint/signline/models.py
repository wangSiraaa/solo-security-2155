"""Domain objects for temporary exhibition route direction-sign changes.

The sign-line domain deliberately keeps four things separate, mirroring the
print-room kernel:

* a **job/page** order and the physical sheets registered against it;
* the **content revision and arrow coordination** carried by a sheet;
* a museum **replacement approval** supported by the old/new handlers' own
  attestations;
* a physical **rack/slot installation** and the visitor-facing direction that
  is actually queryable after mounting.

A candidate sheet in the handover box, or even an approved replacement, is not
the same as an installed sign.  Running guide tours are also observations of
what a guide is currently directing, not an automatic consequence of printing
or approving new artwork.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class ArrowSpec:
    """One approved arrow/direction for a sign location."""

    code: str
    glyph: str
    direction: str
    target_hall: str

    def matches(self, other: "ArrowSpec") -> bool:
        return (
            self.code == other.code
            and self.direction == other.direction
            and self.target_hall == other.target_hall
        )

    def to_dict(self) -> Dict[str, str]:
        return {
            "code": self.code,
            "glyph": self.glyph,
            "direction": self.direction,
            "target_hall": self.target_hall,
        }


@dataclass
class SignContent:
    """Content/version metadata attached to one physical sign sheet."""

    serial: str
    job_id: str
    page_no: int
    revision: str
    arrow: ArrowSpec
    size: str
    artwork_hash: str
    prepared_by: str
    status: str = "registered"  # registered | printing | verified | boxed | mounted | removed

    def to_dict(self) -> Dict[str, Any]:
        return {
            "serial": self.serial,
            "job_id": self.job_id,
            "page_no": self.page_no,
            "revision": self.revision,
            "arrow": self.arrow.to_dict(),
            "size": self.size,
            "artwork_hash": self.artwork_hash,
            "prepared_by": self.prepared_by,
            "status": self.status,
        }


@dataclass
class HandlerAttestation:
    """A real submission by the handler of an old or new physical sheet."""

    actor_id: str
    actor_name: str
    role: str  # old_handler | new_handler
    serial: str
    submitted_at: str
    statement: str
    attestation: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "actor_id": self.actor_id,
            "actor_name": self.actor_name,
            "role": self.role,
            "serial": self.serial,
            "submitted_at": self.submitted_at,
            "statement": self.statement,
            "attestation": self.attestation,
        }


@dataclass
class Location:
    location_id: str
    name: str
    line_id: str
    read_stop_allowed: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "location_id": self.location_id,
            "name": self.name,
            "line_id": self.line_id,
            "read_stop_allowed": self.read_stop_allowed,
        }


@dataclass
class Rack:
    rack_id: str
    location_id: str
    label: str
    accepted_sizes: List[str]
    kind: str = "original"  # original | empty | spare
    mounted_serial: Optional[str] = None
    mounted_revision: Optional[str] = None
    occupied_since_minute: Optional[int] = None
    held_until_minute: Optional[int] = None
    assigned_location_id: Optional[str] = None

    def accepts(self, size: str) -> bool:
        return size in self.accepted_sizes

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rack_id": self.rack_id,
            "location_id": self.location_id,
            "assigned_location_id": self.assigned_location_id,
            "label": self.label,
            "accepted_sizes": list(self.accepted_sizes),
            "kind": self.kind,
            "mounted_serial": self.mounted_serial,
            "mounted_revision": self.mounted_revision,
            "occupied_since_minute": self.occupied_since_minute,
            "held_until_minute": self.held_until_minute,
            "free": self.mounted_serial is None,
        }


@dataclass
class TimeSlot:
    slot_id: str
    starts_at: str
    ends_at: str
    duration_minutes: int = 60

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "starts_at": self.starts_at,
            "ends_at": self.ends_at,
            "duration_minutes": self.duration_minutes,
        }


@dataclass
class ReadPause:
    pause_id: str
    location_id: str
    slot_id: str
    start_minute: int
    end_minute: int
    authorized_by: str
    reason: str
    status: str = "booked"  # booked | started | completed

    def covers(self, minute: int) -> bool:
        return self.start_minute <= minute < self.end_minute

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pause_id": self.pause_id,
            "location_id": self.location_id,
            "slot_id": self.slot_id,
            "start_minute": self.start_minute,
            "end_minute": self.end_minute,
            "authorized_by": self.authorized_by,
            "reason": self.reason,
            "status": self.status,
        }


@dataclass
class ReplacementRequest:
    request_id: str
    line_id: str
    location_id: str
    job_id: str
    page_no: int
    old_serial: str
    new_serial: str
    old_revision: str
    new_revision: str
    approved_arrow: ArrowSpec
    new_arrow: ArrowSpec
    size: str
    reason: str
    created_at: str
    status: str = "draft"  # draft | ready | approved | revoked
    old_attestation: Optional[HandlerAttestation] = None
    new_attestation: Optional[HandlerAttestation] = None
    approval_id: Optional[str] = None
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    revoked_by: Optional[str] = None
    revoked_at: Optional[str] = None
    revoke_reason: Optional[str] = None
    receipt_id: Optional[str] = None
    history: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "request_id": self.request_id,
            "line_id": self.line_id,
            "location_id": self.location_id,
            "job_id": self.job_id,
            "page_no": self.page_no,
            "old_serial": self.old_serial,
            "new_serial": self.new_serial,
            "old_revision": self.old_revision,
            "new_revision": self.new_revision,
            "approved_arrow": self.approved_arrow.to_dict(),
            "new_arrow": self.new_arrow.to_dict(),
            "size": self.size,
            "reason": self.reason,
            "created_at": self.created_at,
            "status": self.status,
            "old_attestation": self.old_attestation.to_dict()
            if self.old_attestation
            else None,
            "new_attestation": self.new_attestation.to_dict()
            if self.new_attestation
            else None,
            "approval_id": self.approval_id,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "revoked_by": self.revoked_by,
            "revoked_at": self.revoked_at,
            "revoke_reason": self.revoke_reason,
            "receipt_id": self.receipt_id,
            "history": list(self.history),
        }


@dataclass
class HandoverReceipt:
    """The print desk's traceable handover document for one substitution."""

    receipt_id: str
    request_id: str
    approval_id: str
    line_id: str
    location_id: str
    job_id: str
    page_no: int
    old_paper: Dict[str, Any]
    candidate_paper: Dict[str, Any]
    issued_effective_revision: str
    approved_replacement_revision: str
    arrow: ArrowSpec
    size: str
    issued_by: str
    issued_at: str
    verification: Dict[str, Any] = field(default_factory=dict)
    status: str = "issued"  # issued | candidate_seen | installed | pending_rack
    install_order_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.receipt_id,
            "request_id": self.request_id,
            "approval_id": self.approval_id,
            "line_id": self.line_id,
            "location_id": self.location_id,
            "job_id": self.job_id,
            "page_no": self.page_no,
            "old_paper": dict(self.old_paper),
            "candidate_paper": dict(self.candidate_paper),
            "issued_effective_revision": self.issued_effective_revision,
            "approved_replacement_revision": self.approved_replacement_revision,
            "arrow": self.arrow.to_dict(),
            "size": self.size,
            "issued_by": self.issued_by,
            "issued_at": self.issued_at,
            "verification": dict(self.verification),
            "status": self.status,
            "install_order_ids": list(self.install_order_ids),
        }


@dataclass
class InstallOrder:
    order_id: str
    receipt_id: str
    request_id: str
    location_id: str
    rack_id: str
    strategy: str
    status: str  # mounted | pending_rack | kept_old | deferred | rejected
    created_at: str
    at_minute: Optional[int] = None
    old_serial: Optional[str] = None
    new_serial: Optional[str] = None
    reason: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    events: List[Dict[str, Any]] = field(default_factory=list)
    visitor_confirmation: Optional[Dict[str, Any]] = None

    def add_event(self, kind: str, detail: str, **refs: Any) -> None:
        self.events.append(
            {"kind": kind, "detail": detail, "at_minute": self.at_minute, **refs}
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "order_id": self.order_id,
            "receipt_id": self.receipt_id,
            "request_id": self.request_id,
            "location_id": self.location_id,
            "rack_id": self.rack_id,
            "strategy": self.strategy,
            "status": self.status,
            "created_at": self.created_at,
            "at_minute": self.at_minute,
            "old_serial": self.old_serial,
            "new_serial": self.new_serial,
            "reason": self.reason,
            "details": dict(self.details),
            "events": list(self.events),
            "visitor_confirmation": self.visitor_confirmation,
        }


@dataclass
class GuideTour:
    tour_id: str
    line_id: str
    guide_name: str
    started_at: str
    status: str = "running"
    current_hall: str = ""
    directed_arrow: Optional[ArrowSpec] = None
    source_location_id: Optional[str] = None
    source_serial: Optional[str] = None
    route: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tour_id": self.tour_id,
            "line_id": self.line_id,
            "guide_name": self.guide_name,
            "started_at": self.started_at,
            "status": self.status,
            "current_hall": self.current_hall,
            "directed_arrow": self.directed_arrow.to_dict()
            if self.directed_arrow
            else None,
            "source_location_id": self.source_location_id,
            "source_serial": self.source_serial,
            "route": list(self.route),
        }


@dataclass
class GuideObservation:
    observation_id: str
    tour_id: str
    at_minute: int
    observed_at: str
    directed_hall: str
    arrow: Dict[str, str]
    source_serial: str
    source_revision: Optional[str]
    note: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "tour_id": self.tour_id,
            "at_minute": self.at_minute,
            "observed_at": self.observed_at,
            "directed_hall": self.directed_hall,
            "arrow": self.arrow,
            "source_serial": self.source_serial,
            "source_revision": self.source_revision,
            "note": self.note,
        }


@dataclass
class VisitorQuery:
    location_id: str
    at_minute: int
    queried_at: str
    direction: Optional[Dict[str, str]]
    target_hall: Optional[str]
    effective_serial: Optional[str]
    effective_revision: Optional[str]
    rack_id: Optional[str]
    readable: bool
    source: str
    reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "location_id": self.location_id,
            "at_minute": self.at_minute,
            "queried_at": self.queried_at,
            "direction": self.direction,
            "target_hall": self.target_hall,
            "effective_serial": self.effective_serial,
            "effective_revision": self.effective_revision,
            "rack_id": self.rack_id,
            "readable": self.readable,
            "source": self.source,
            "reason": self.reason,
        }
