"""Orchestration for approved direction-sign replacement and rack installation.

The service composes the existing :class:`ReleaseService` as the durable
physical-paper / pickup-ticket kernel.  It adds the museum-specific gates that
the print-room kernel does not know about:

* handler-submitted replacement attestations and museum approval;
* a handover receipt tracing old paper, candidate paper and effective revision;
* rack size/slot/read-stop constraints and install orders;
* visitor-facing direction queries and guide-tour observations.

The central rule is enforced here: a same-page new sheet registered at the
printer is only the job's newest *active physical sheet*; it never validates
the old pickup ticket and never becomes visitor-effective without an active
approval, a verified receipt and a completed rack mount.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..models import LocKind, Side
from ..service import ReleaseService
from .errors import (
    ArrowCoordinationMismatch,
    AttestationMissing,
    ReadStopNotAllowed,
    ReceiptUnknown,
    ReplacementNotApproved,
    RequestUnknown,
    SignLineError,
)
from .models import (
    ArrowSpec,
    GuideObservation,
    GuideTour,
    HandlerAttestation,
    HandoverReceipt,
    InstallOrder,
    Location,
    Rack,
    ReplacementRequest,
    ReadPause,
    SignContent,
    TimeSlot,
    VisitorQuery,
)

INSTALL_DESK = "展线装架席"
MUSEUM = "地方展馆"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _attestation_hash(payload: Dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class SignLineService:
    def __init__(
        self,
        release: Optional[ReleaseService] = None,
        *,
        clock=None,
        museum: str = MUSEUM,
    ):
        self.release = release or ReleaseService(clock=clock or _now)
        self.clock = clock or _now
        self.museum = museum
        self._seq = 0
        self._counters: Dict[str, int] = {}

        self.locations: Dict[str, Location] = {}
        self.racks: Dict[str, Rack] = {}
        self.slots: Dict[str, TimeSlot] = {}
        self.pauses: Dict[str, ReadPause] = {}
        self.requests: Dict[str, ReplacementRequest] = {}
        self.receipts: Dict[str, HandoverReceipt] = {}
        self.orders: Dict[str, InstallOrder] = {}
        self.tours: Dict[str, GuideTour] = {}
        self.observations: List[GuideObservation] = []
        self.content: Dict[str, SignContent] = {}
        self.timeline: List[Dict[str, Any]] = []
        self.active_rack: Dict[str, str] = {}

    # ------------------------------------------------------------------ IDs
    def _next_id(self, prefix: str) -> str:
        n = self._counters.get(prefix, 0) + 1
        self._counters[prefix] = n
        return f"{prefix}-{n:04d}"

    def _event(
        self,
        kind: str,
        detail: str,
        *,
        at_minute: Optional[int] = None,
        **refs: Any,
    ) -> Dict[str, Any]:
        self._seq += 1
        event = {
            "seq": self._seq,
            "at": self.clock(),
            "at_minute": at_minute,
            "kind": kind,
            "detail": detail,
            "refs": refs,
        }
        self.timeline.append(event)
        return event

    # ------------------------------------------------------------- setup
    def add_location(
        self, location_id: str, name: str, line_id: str, *, read_stop_allowed: bool
    ) -> Location:
        if location_id in self.locations:
            raise SignLineError(f"location {location_id!r} already exists")
        loc = Location(
            location_id=location_id,
            name=name,
            line_id=line_id,
            read_stop_allowed=read_stop_allowed,
        )
        self.locations[location_id] = loc
        self._event(
            "location.added",
            f"{name} ({location_id}) read_stop_allowed={read_stop_allowed}",
            location_id=location_id,
        )
        return loc

    def add_slot(self, slot_id: str, starts_at: str, ends_at: str, duration_minutes: int = 60) -> TimeSlot:
        slot = TimeSlot(slot_id, starts_at, ends_at, duration_minutes)
        self.slots[slot_id] = slot
        self._event("slot.added", f"time slot {slot_id}: {starts_at}..{ends_at}", slot_id=slot_id)
        return slot

    def add_rack(
        self,
        rack_id: str,
        location_id: str,
        accepted_sizes: List[str],
        *,
        kind: str = "original",
        label: Optional[str] = None,
        add_release_cell: bool = True,
    ) -> Rack:
        if rack_id in self.racks:
            raise SignLineError(f"rack {rack_id!r} already exists")
        rack = Rack(
            rack_id=rack_id,
            location_id=location_id,
            label=label or rack_id,
            accepted_sizes=list(accepted_sizes),
            kind=kind,
        )
        self.racks[rack_id] = rack
        if add_release_cell:
            # The print-room kernel uses a locked cell with the same id as the
            # physical rack/position, so paper receipts and pickup tickets can
            # be reconstructed by serial and location.
            self.release.add_cell(rack_id)
        self._event(
            "rack.added",
            f"rack {rack_id} at {location_id} accepts {accepted_sizes} ({kind})",
            rack_id=rack_id,
            location_id=location_id,
        )
        return rack

    def add_handover_box(self, box_id: str) -> None:
        self.release.add_cell(box_id)
        self._event("handover_box.added", f"handover box {box_id}", box_id=box_id)

    def add_guide_tour(
        self,
        tour_id: str,
        *,
        line_id: str,
        guide_name: str,
        started_at: str,
        current_hall: str,
        arrow: ArrowSpecLike,
        source_location_id: str,
        source_serial: str,
        route: Optional[List[str]] = None,
    ) -> GuideTour:
        tour = GuideTour(
            tour_id=tour_id,
            line_id=line_id,
            guide_name=guide_name,
            started_at=started_at,
            current_hall=current_hall,
            directed_arrow=arrow if isinstance(arrow, ArrowSpec) else ArrowSpec(**arrow),
            source_location_id=source_location_id,
            source_serial=source_serial,
            route=list(route or []),
        )
        self.tours[tour_id] = tour
        self._event(
            "guide.started",
            f"guide {guide_name} on {tour_id} currently directs {current_hall}",
            tour_id=tour_id,
            source_serial=source_serial,
        )
        return tour

    # ------------------------------------------------------- paper events
    def submit_sign_job(
        self, job_id: str, recipient: str = INSTALL_DESK, *, pages: int = 1, in_person: bool = True
    ):
        self.release.sign_commitment(recipient, job_id, in_person=in_person)
        return self.release.submit_job(job_id, recipient, pages=pages, in_person=in_person)

    def register_printing_paper(
        self, serial: str, job_id: str, page_no: int, content: SignContent
    ):
        """Register a physical sheet that exists at the printer but is not ready."""
        sheet = self.release.register_sheet(serial, job_id, page_no)
        content.status = "printing"
        self.content[serial] = content
        self._event(
            "sign_paper.registered_printing",
            f"{serial} revision {content.revision} is still printing for {job_id} p{page_no}",
            serial=serial,
            job_id=job_id,
            page_no=page_no,
        )
        return sheet

    def place_verified_paper(
        self,
        serial: str,
        job_id: str,
        page_no: int,
        owner: str,
        cell_id: str,
        content: SignContent,
    ):
        """Create and fully verify a sign sheet and place it in a cell/rack."""
        sheet = self.release.place_confirmed_sheet(
            serial, job_id, page_no, owner, cell_id
        )
        content.status = "mounted" if cell_id in self.racks else "boxed"
        self.content[serial] = content
        self._event(
            "sign_paper.verified_placed",
            f"{serial} revision {content.revision} arrow {content.arrow.code} in {cell_id}",
            serial=serial,
            cell_id=cell_id,
            revision=content.revision,
        )
        return sheet

    def verify_and_box_candidate(
        self,
        serial: str,
        box_id: str,
        *,
        owner: str = "展线方向牌",
        verifier: str = "印牌台-核验员",
    ) -> None:
        """Verify both reconstructed faces and move a printed candidate to box."""
        content = self.content[serial]
        self.release.report_face(
            serial,
            Side.FRONT,
            job_id=content.job_id,
            candidates=[owner],
            station=box_id,
            reported_by=verifier,
            note=f"版次 {content.revision}；图向 {content.arrow.code}->{content.arrow.target_hall}",
        )
        self.release.report_face(
            serial,
            Side.BACK,
            job_id=content.job_id,
            candidates=[owner],
            station=box_id,
            reported_by=verifier,
            note="牌背/装架信息核验",
        )
        self.release.report_receipt(
            serial,
            LocKind.CELL,
            cell_id=box_id,
            station=verifier,
            detail="新牌已核好，放入交接箱",
        )
        content.status = "boxed"
        self._event(
            "sign_paper.candidate_verified_boxed",
            f"candidate {serial} revision {content.revision} verified and in {box_id}",
            serial=serial,
            box_id=box_id,
        )

    def create_old_rack_sign(
        self,
        *,
        location_id: str,
        rack_id: str,
        job_id: str,
        custodian: str,
        serial: str,
        content: SignContent,
        occupied_since_minute: int = 0,
    ) -> Dict[str, Any]:
        """Place the current approved sign in its rack and leave a pickup number."""
        self.submit_sign_job(job_id, custodian, pages=1, in_person=True)
        self.place_verified_paper(
            serial, job_id, 1, custodian, rack_id, content
        )
        slip = self.release.sign_claim(custodian)
        rack = self.racks[rack_id]
        rack.mounted_serial = serial
        rack.mounted_revision = content.revision
        rack.occupied_since_minute = occupied_since_minute
        self.active_rack[location_id] = rack_id
        self._event(
            "rack.occupied",
            f"rack {rack_id} occupied by current sign {serial} from minute {occupied_since_minute}",
            rack_id=rack_id,
            serial=serial,
            at_minute=occupied_since_minute,
        )
        self._event(
            "old_sign.pickup_ticket",
            f"old sign {serial} in {rack_id} has pickup ticket {slip.ticket_id}",
            ticket_id=slip.ticket_id,
            serial=serial,
            rack_id=rack_id,
        )
        return {"ticket": slip.to_dict(), "ticket_id": slip.ticket_id}

    # ------------------------------------------------------- replacement gate
    def open_request(
        self,
        *,
        line_id: str,
        location_id: str,
        job_id: str,
        page_no: int,
        old_serial: str,
        new_serial: str,
        old_revision: str,
        new_revision: str,
        approved_arrow,
        new_arrow,
        size: str,
        reason: str,
    ) -> ReplacementRequest:
        rid = self._next_id("REQ")
        req = ReplacementRequest(
            request_id=rid,
            line_id=line_id,
            location_id=location_id,
            job_id=job_id,
            page_no=page_no,
            old_serial=old_serial,
            new_serial=new_serial,
            old_revision=old_revision,
            new_revision=new_revision,
            approved_arrow=approved_arrow if isinstance(approved_arrow, ArrowSpec) else ArrowSpec(**approved_arrow),
            new_arrow=new_arrow if isinstance(new_arrow, ArrowSpec) else ArrowSpec(**new_arrow),
            size=size,
            reason=reason,
            created_at=self.clock(),
        )
        self.requests[rid] = req
        self._event(
            "replacement.request_opened",
            f"request {rid}: {old_serial} ({old_revision}) -> {new_serial} ({new_revision})",
            request_id=rid,
            location_id=location_id,
            job_id=job_id,
        )
        return req

    def submit_handler_attestation(
        self,
        request_id: str,
        *,
        actor_id: str,
        actor_name: str,
        role: str,
        statement: str,
        submitted_at: Optional[str] = None,
    ):
        req = self._require_request(request_id)
        if role not in ("old_handler", "new_handler"):
            raise SignLineError(f"unknown handler role {role!r}")
        serial = req.old_serial if role == "old_handler" else req.new_serial
        ts = submitted_at or self.clock()
        digest = _attestation_hash(
            {
                "request_id": request_id,
                "actor_id": actor_id,
                "actor_name": actor_name,
                "role": role,
                "serial": serial,
                "submitted_at": ts,
                "statement": statement,
            }
        )
        att = HandlerAttestation(
            actor_id=actor_id,
            actor_name=actor_name,
            role=role,
            serial=serial,
            submitted_at=ts,
            statement=statement,
            attestation=digest,
        )
        if role == "old_handler":
            req.old_attestation = att
        else:
            req.new_attestation = att
        if req.old_attestation is not None and req.new_attestation is not None:
            req.status = "ready"
        self._event(
            "replacement.handler_attested",
            f"{role} {actor_name} ({actor_id}) attested {serial}",
            request_id=request_id,
            role=role,
            serial=serial,
            attestation=digest,
        )
        return att

    def approve_request(self, request_id: str, *, approved_by: str) -> ReplacementRequest:
        req = self._require_request(request_id)
        if req.status == "revoked":
            raise ReplacementNotApproved(
                f"request {request_id} was revoked; reinstate it before approval"
            )
        if req.old_attestation is None or req.new_attestation is None:
            raise AttestationMissing(
                "old and new sheet handlers must both submit replacement endorsements"
            )
        candidate = self.content.get(req.new_serial)
        if candidate is None or candidate.status not in ("verified", "boxed", "mounted"):
            raise SignLineError(
                f"candidate {req.new_serial} is not verified physical paper yet"
            )
        if not req.new_arrow.matches(req.approved_arrow):
            raise ArrowCoordinationMismatch(
                f"new arrow {req.new_arrow.code} does not match approved "
                f"{req.approved_arrow.code} for {req.location_id}"
            )
        req.approval_id = self._next_id("APR")
        req.status = "approved"
        req.approved_by = approved_by
        req.approved_at = self.clock()
        req.history.append(
            {"at": req.approved_at, "action": "approved", "by": approved_by}
        )
        self._event(
            "replacement.approved",
            f"{self.museum} approved substitution {req.approval_id} for request {request_id}",
            request_id=request_id,
            approval_id=req.approval_id,
            approved_by=approved_by,
        )
        return req

    def revoke_request(
        self, request_id: str, *, revoked_by: str, reason: str
    ) -> ReplacementRequest:
        req = self._require_request(request_id)
        req.status = "revoked"
        req.revoked_by = revoked_by
        req.revoked_at = self.clock()
        req.revoke_reason = reason
        req.history.append(
            {
                "at": req.revoked_at,
                "action": "revoked",
                "by": revoked_by,
                "reason": reason,
            }
        )
        self._event(
            "replacement.revoked",
            f"only replacement approval for request {request_id} revoked: {reason}",
            request_id=request_id,
            revoked_by=revoked_by,
        )
        return req

    def revoke_job_approvals(self, job_id: str, *, revoked_by: str, reason: str) -> List[str]:
        """Revoke only active substitution approvals whose order is ``job_id``."""
        ids = [
            rid
            for rid, req in self.requests.items()
            if req.job_id == job_id and req.status == "approved"
        ]
        for rid in ids:
            self.revoke_request(rid, revoked_by=revoked_by, reason=reason)
        return ids

    def reinstate_request(self, request_id: str, *, restored_by: str, reason: str) -> ReplacementRequest:
        req = self._require_request(request_id)
        if req.status != "revoked":
            raise SignLineError(f"request {request_id} is not revoked")
        req.status = "approved"
        req.history.append(
            {
                "at": self.clock(),
                "action": "reinstated",
                "by": restored_by,
                "reason": reason,
                "approval_id": req.approval_id,
            }
        )
        self._event(
            "replacement.reinstated",
            f"same approval/receipt chain for request {request_id} restored: {reason}",
            request_id=request_id,
            restored_by=restored_by,
        )
        return req

    def issue_handover_receipt(
        self,
        request_id: str,
        *,
        old_pickup_ticket_id: str,
        issued_by: str = "印牌台-交接员",
    ) -> HandoverReceipt:
        req = self._require_request(request_id)
        if req.status != "approved" or not req.approval_id:
            raise ReplacementNotApproved(
                f"request {request_id} has no active museum approval"
            )
        old_content = self.content[req.old_serial]
        new_content = self.content[req.new_serial]
        old_recon = self.release.reconstruct(req.old_serial)
        new_recon = self.release.reconstruct(req.new_serial)
        receipt = HandoverReceipt(
            receipt_id=self._next_id("HR"),
            request_id=req.request_id,
            approval_id=req.approval_id,
            line_id=req.line_id,
            location_id=req.location_id,
            job_id=req.job_id,
            page_no=req.page_no,
            old_paper={
                "serial": req.old_serial,
                "revision": req.old_revision,
                "arrow": old_content.arrow.to_dict(),
                "size": old_content.size,
                "artwork_hash": old_content.artwork_hash,
                "prepared_by": old_content.prepared_by,
                "handler_attestation": req.old_attestation.to_dict()
                if req.old_attestation
                else None,
                "pickup_ticket_id": old_pickup_ticket_id,
                "reconstruction": old_recon,
            },
            candidate_paper={
                "serial": req.new_serial,
                "revision": req.new_revision,
                "arrow": new_content.arrow.to_dict(),
                "size": new_content.size,
                "artwork_hash": new_content.artwork_hash,
                "prepared_by": new_content.prepared_by,
                "handler_attestation": req.new_attestation.to_dict()
                if req.new_attestation
                else None,
                "reconstruction": new_recon,
            },
            issued_effective_revision=req.old_revision,
            approved_replacement_revision=req.new_revision,
            arrow=req.new_arrow,
            size=req.size,
            issued_by=issued_by,
            issued_at=self.clock(),
            verification={
                "both_handler_attestations": True,
                "museum_approval_active": True,
                "candidate_face_reconstruction": new_recon,
                "arrow_matches_approved_coordination": req.new_arrow.matches(req.approved_arrow),
                "old_paper_traceable": old_recon["serial"] == req.old_serial,
                "candidate_paper_traceable": new_recon["serial"] == req.new_serial,
                "note": "回单开具时旧牌仍是来客可见的有效版；新纸须装架并经入口查询确认后才换版",
            },
        )
        self.receipts[receipt.receipt_id] = receipt
        req.receipt_id = receipt.receipt_id
        self._event(
            "handover.receipt_issued",
            f"receipt {receipt.receipt_id} traces old {req.old_serial}, candidate {req.new_serial}, "
            f"effective {receipt.issued_effective_revision}",
            receipt_id=receipt.receipt_id,
            request_id=request_id,
        )
        return receipt

    def mark_candidate_seen_in_box(
        self, receipt_id: str, *, observer: str = "交接席-箱检员"
    ) -> HandoverReceipt:
        receipt = self._require_receipt(receipt_id)
        receipt.status = "candidate_seen"
        serial = receipt.candidate_paper["serial"]
        recon = self.release.reconstruct(serial)
        self._event(
            "handover.box_seen",
            f"交接席在箱中看到新牌 {serial}；导览与来客入口仍不得报为已换",
            receipt_id=receipt_id,
            serial=serial,
            cell_id=recon.get("cell_id"),
            observer=observer,
        )
        return receipt

    # ------------------------------------------------------------- queries
    def _require_request(self, request_id: str) -> ReplacementRequest:
        req = self.requests.get(request_id)
        if req is None:
            raise RequestUnknown(f"no replacement request {request_id!r}")
        return req

    def _require_receipt(self, receipt_id: str) -> HandoverReceipt:
        receipt = self.receipts.get(receipt_id)
        if receipt is None:
            raise ReceiptUnknown(f"no handover receipt {receipt_id!r}")
        return receipt

    def _require_rack(self, rack_id: str) -> Rack:
        rack = self.racks.get(rack_id)
        if rack is None:
            raise SignLineError(f"no rack {rack_id!r}")
        return rack

    def ticket_for_sheet(self, serial: str) -> Optional[Dict[str, Any]]:
        for slip in self.release._tickets.values():
            if serial in slip.sheets:
                return slip.to_dict()
        return None

    def page_query(self, custodian: str, page_no: int, *, old_ticket_id: Optional[str] = None) -> Dict[str, Any]:
        """Answer the page-level "active paper" query used by the print desk.

        ``ReleaseService.active_sheet_for_page`` intentionally returns the newest
        live physical sheet for the job/page.  After a same-page reprint that is
        the printer-mouth candidate, even while the verified old sheet remains
        in its rack and its own pickup ticket still validates.
        """
        active = self.release.active_sheet_for_page(custodian, page_no)
        record = self.release._records.get(custodian)
        job_id = record.job_id if record is not None else None
        job = self.release._jobs.get(job_id) if job_id else None
        serials = list(job.page_serials.get(page_no, [])) if job else []
        old_valid = None
        if old_ticket_id is not None:
            old_valid = self.release.validate_ticket(old_ticket_id)
        active_content = self.content.get(active["serial"]) if active else None
        return {
            "custodian": custodian,
            "job_id": job_id,
            "page_no": page_no,
            "job_page_serials_newest_last": serials,
            "active_serial": active["serial"] if active else None,
            "active_physical_state": active,
            "active_content_revision": active_content.revision if active_content else None,
            "old_pickup_ticket_id": old_ticket_id,
            "old_pickup_ticket_valid": old_valid,
            "interpretation": (
                "页查询的活动纸张按工单页号取最新未失效实纸；"
                "它是打印机口新张时，不代表旧取件号失效，也不代表新张已可放行/装架"
            ),
        }

    def policy_for_request(self, request_id: str) -> Dict[str, Any]:
        req = self._require_request(request_id)
        candidate = self.content.get(req.new_serial)
        if req.status != "approved":
            decision = "KEEP_OLD_SIGN_AND_OLD_PICKUP"
            reason = (
                f"馆方替补认可状态为 {req.status}；备印/新稿不能撤下已批准旧牌，"
                "同一旧取件号也不能承接未装架新牌"
            )
        elif candidate is None or candidate.status not in ("verified", "boxed", "mounted"):
            decision = "KEEP_OLD_PENDING_VERIFIED_NEW_PAPER"
            reason = "馆方已批准，但候用纸尚未完成两面核验/入交接箱"
        elif not req.new_arrow.matches(req.approved_arrow):
            decision = "KEEP_OLD_ARROW_MISMATCH"
            reason = "新牌图向与本次批准的箭头配合不一致"
        else:
            decision = "REPLACE_WITH_VERIFIED_NEW_PAPER_AT_INSTALL"
            reason = "认可、实纸与图向齐备；仍须凭回单装架并经来客入口查询确认"
        return {
            "request_id": request_id,
            "status": req.status,
            "decision": decision,
            "reason": reason,
            "old_serial": req.old_serial,
            "new_serial": req.new_serial,
            "old_revision": req.old_revision,
            "new_revision": req.new_revision,
        }

    def collect_old_sign(self, ticket_id: str, *, present: bool = True):
        """The old sign remains collectible when no substitution is intended."""
        return self.release.deliver(ticket_id, present=present)

    # ------------------------------------------------------------- slots
    def book_read_pause(
        self,
        location_id: str,
        slot_id: str,
        *,
        start_minute: int,
        end_minute: int,
        authorized_by: str,
        reason: str,
    ) -> ReadPause:
        loc = self.locations.get(location_id)
        if loc is None:
            raise SignLineError(f"no location {location_id!r}")
        if not loc.read_stop_allowed:
            raise ReadStopNotAllowed(
                f"location {location_id} ({loc.name}) is an entrance that cannot stop reading"
            )
        if slot_id not in self.slots:
            raise SignLineError(f"no slot {slot_id!r}")
        if end_minute <= start_minute:
            raise SignLineError("read pause end must be after start")
        pause = ReadPause(
            pause_id=self._next_id("PAUSE"),
            location_id=location_id,
            slot_id=slot_id,
            start_minute=start_minute,
            end_minute=end_minute,
            authorized_by=authorized_by,
            reason=reason,
        )
        self.pauses[pause.pause_id] = pause
        self._event(
            "read_pause.booked",
            f"{location_id} may stop reading {start_minute}-{end_minute} min in {slot_id}",
            pause_id=pause.pause_id,
            location_id=location_id,
            slot_id=slot_id,
            at_minute=start_minute,
        )
        return pause

    def active_read_pause(self, location_id: str, at_minute: int) -> Optional[ReadPause]:
        for pause in self.pauses.values():
            if pause.location_id == location_id and pause.covers(at_minute):
                return pause
        return None

    # ------------------------------------------------------------- install
    def install_from_receipt(
        self,
        receipt_id: str,
        rack_id: str,
        *,
        at_minute: int = 0,
        pause_minutes: int = 0,
        slot_id: Optional[str] = None,
        pause_id: Optional[str] = None,
        actor: str = "装架席-当班",
        activate: bool = True,
        note: str = "",
    ) -> InstallOrder:
        receipt = self._require_receipt(receipt_id)
        req = self._require_request(receipt.request_id)
        rack = self._require_rack(rack_id)
        location_id = receipt.location_id
        location = self.locations.get(location_id)

        order = InstallOrder(
            order_id=self._next_id("INS"),
            receipt_id=receipt.receipt_id,
            request_id=req.request_id,
            location_id=location_id,
            rack_id=rack_id,
            strategy="",
            status="",
            created_at=self.clock(),
            at_minute=at_minute,
            old_serial=receipt.old_paper["serial"],
            new_serial=receipt.candidate_paper["serial"],
        )
        self.orders[order.order_id] = order
        receipt.install_order_ids.append(order.order_id)
        order.add_event(
            "application.received",
            f"装架席凭回单 {receipt_id} 申请把 {order.new_serial} 装到 {rack_id}",
            actor=actor,
        )

        # Gate 1: the museum approval must still be active for this exact chain.
        if req.status != "approved":
            order.strategy = "gate_keep_old"
            order.status = "kept_old"
            order.reason = f"替换认可当前状态为 {req.status}；同一申请不得换用新牌"
            order.details["approval_status"] = req.status
            order.add_event("install.kept_old", order.reason)
            self._event(
                "install.kept_old",
                f"receipt {receipt_id} repeated after approval {req.status}; old sign retained",
                receipt_id=receipt_id,
                order_id=order.order_id,
                location_id=location_id,
                at_minute=at_minute,
            )
            return order

        # Gate 2: arrow coordination.
        if not req.new_arrow.matches(req.approved_arrow):
            raise ArrowCoordinationMismatch(
                f"receipt {receipt_id} arrow {req.new_arrow.code} differs from approved coordination"
            )

        # Gate 3: rack size.  A mismatch is a pending installation record, not
        # a silent mount and not destruction of the approved receipt.
        if not rack.accepts(receipt.size):
            order.strategy = "size_gate"
            order.status = "pending_rack"
            order.reason = (
                f"现用支架 {rack_id} 拒收尺寸 {receipt.size}；"
                f"该架可接受 {rack.accepted_sizes}"
            )
            order.details = {
                "required_size": receipt.size,
                "accepted_sizes": list(rack.accepted_sizes),
                "receipt_retained": True,
            }
            order.add_event("install.pending_rack", order.reason)
            receipt.status = "pending_rack"
            self._event(
                "install.pending_rack",
                f"order {order.order_id} pending: {order.reason}",
                receipt_id=receipt_id,
                order_id=order.order_id,
                rack_id=rack_id,
                at_minute=at_minute,
            )
            return order

        # Resolve / create the brief read-stop authorization.
        pause: Optional[ReadPause] = None
        if pause_id is not None:
            pause = self.pauses.get(pause_id)
            if pause is None:
                raise SignLineError(f"no read pause {pause_id!r}")
        elif pause_minutes > 0:
            if slot_id is None:
                raise SignLineError("a read pause requires a slot_id")
            pause = self.book_read_pause(
                location_id,
                slot_id,
                start_minute=max(0, at_minute - pause_minutes),
                end_minute=at_minute,
                authorized_by=actor,
                reason=note or "换线装架短暂停读",
            )

        occupied_here = rack.mounted_serial
        if occupied_here is not None and pause is None:
            raise ReadStopNotAllowed(
                f"rack {rack_id} still holds {occupied_here}; reusing it needs an authorized read stop"
            )
        if pause is not None and location is not None and not location.read_stop_allowed:
            raise ReadStopNotAllowed(
                f"location {location_id} cannot stop reading"
            )

        if occupied_here is not None:
            order.strategy = "stop_reuse_original"
        elif rack.kind == "spare":
            order.strategy = "spare_no_stop"
            rack.assigned_location_id = location_id
        else:
            order.strategy = "empty_mount"

        if pause is not None:
            pause.status = "started"
            self._order_event(
                order,
                "read_pause.started",
                f"停读开始 {pause.start_minute}-{pause.end_minute} min",
                minute=pause.start_minute,
                pause_id=pause.pause_id,
            )
            self._event(
                "read_pause.started",
                f"{location_id} reading paused at {pause.start_minute} min",
                pause_id=pause.pause_id,
                location_id=location_id,
                at_minute=pause.start_minute,
            )

        # Reuse the occupied original rack: take the old sign down at the start
        # of the authorized pause and settle its original pickup number.
        if occupied_here is not None:
            self._remove_rack_sign(
                rack,
                occupied_here,
                order,
                receipt=receipt,
                actor=actor,
                minute=pause.start_minute if pause is not None else at_minute,
            )

        # The new physical sheet moves from its box/printer state into the rack
        # through the same sensor-receipt kernel used by the print room.
        new_serial = receipt.candidate_paper["serial"]
        self.release.report_receipt(
            new_serial,
            LocKind.CELL,
            cell_id=rack.rack_id,
            station=actor,
            detail=f"mounted with handover receipt {receipt.receipt_id}",
        )
        rack.mounted_serial = new_serial
        rack.mounted_revision = receipt.approved_replacement_revision
        rack.occupied_since_minute = at_minute
        if rack.kind == "spare":
            slot = self.slots.get(slot_id) if slot_id else None
            rack.held_until_minute = slot.duration_minutes if slot else at_minute
        if new_serial in self.content:
            self.content[new_serial].status = "mounted"
        self._order_event(
            order,
            "rack.sign_mounted",
            f"new sign {new_serial} ({receipt.approved_replacement_revision}) mounted in {rack_id}",
            minute=at_minute,
        )
        self._event(
            "rack.sign_mounted",
            f"{new_serial} mounted in {rack_id} for {location_id}",
            receipt_id=receipt_id,
            order_id=order.order_id,
            rack_id=rack_id,
            serial=new_serial,
            at_minute=at_minute,
        )

        # If the receipt's location was already represented by another active
        # rack (an empty rack or the single spare), switch the visitor entry to
        # the newly mounted rack only after the new paper is physically up.
        previous_rack_id = self.active_rack.get(location_id)
        if activate and previous_rack_id and previous_rack_id != rack.rack_id:
            previous = self.racks[previous_rack_id]
            if previous.mounted_serial is not None:
                self._remove_rack_sign(
                    previous,
                    previous.mounted_serial,
                    order,
                    receipt=receipt,
                    actor=actor,
                    minute=at_minute,
                    reason="新架已先装好；旧原架随后撤下，来客方向不出现空档",
                )
        if activate:
            self.active_rack[location_id] = rack.rack_id

        if pause is not None:
            pause.status = "completed"
            self._order_event(
                order,
                "read_pause.completed",
                "短暂停读结束，新牌已在架",
                minute=pause.end_minute,
                pause_id=pause.pause_id,
            )
            self._event(
                "read_pause.completed",
                f"{location_id} reading resumed at {pause.end_minute} min",
                pause_id=pause.pause_id,
                location_id=location_id,
                at_minute=pause.end_minute,
            )

        order.status = "mounted"
        receipt.status = "installed"
        self._event(
            "install.mounted",
            f"order {order.order_id} completed via {order.strategy}",
            order_id=order.order_id,
            receipt_id=receipt_id,
            location_id=location_id,
            rack_id=rack_id,
            at_minute=at_minute,
        )
        return order

    def _order_event(
        self, order: InstallOrder, kind: str, detail: str, *, minute: int, **refs: Any
    ) -> None:
        order.events.append({"kind": kind, "detail": detail, "at_minute": minute, **refs})

    def _remove_rack_sign(
        self,
        rack: Rack,
        serial: str,
        order: InstallOrder,
        *,
        receipt: HandoverReceipt,
        actor: str,
        minute: int,
        reason: str = "旧牌下架并保留为可追溯原纸",
    ) -> None:
        ticket_id = receipt.old_paper.get("pickup_ticket_id")
        delivered_ticket = None
        if ticket_id and ticket_id in self.release._tickets:
            slip = self.release._tickets[ticket_id]
            if not slip.delivered and slip.valid:
                outcome = self.release.deliver(ticket_id, present=True)
                delivered_ticket = outcome.ticket_id
        rack.mounted_serial = None
        rack.mounted_revision = None
        rack.occupied_since_minute = None
        if serial in self.content:
            self.content[serial].status = "removed"
        self._order_event(
            order,
            "rack.sign_removed",
            f"old sign {serial} removed from {rack.rack_id}; {reason}",
            minute=minute,
            ticket_id=delivered_ticket or ticket_id,
            actor=actor,
        )
        self._event(
            "rack.sign_removed",
            f"old sign {serial} removed from {rack.rack_id}",
            rack_id=rack.rack_id,
            serial=serial,
            ticket_id=delivered_ticket or ticket_id,
            at_minute=minute,
        )

    # ------------------------------------------------------- visitor/guides
    def defer_installation(
        self,
        receipt_id: str,
        *,
        strategy: str,
        reason: str,
        at_minute: int = 0,
    ) -> InstallOrder:
        """Record that an order is deliberately not executed in this slot."""
        receipt = self._require_receipt(receipt_id)
        req = self._require_request(receipt.request_id)
        order = InstallOrder(
            order_id=self._next_id("INS"),
            receipt_id=receipt.receipt_id,
            request_id=req.request_id,
            location_id=receipt.location_id,
            rack_id=None,
            strategy=strategy,
            status="deferred",
            created_at=self.clock(),
            at_minute=at_minute,
            old_serial=receipt.old_paper["serial"],
            new_serial=receipt.candidate_paper["serial"],
            reason=reason,
        )
        self.orders[order.order_id] = order
        receipt.install_order_ids.append(order.order_id)
        order.add_event("install.deferred", reason)
        self._event(
            "install.deferred",
            f"receipt {receipt_id} deferred under {strategy}: {reason}",
            receipt_id=receipt_id,
            order_id=order.order_id,
            location_id=receipt.location_id,
            at_minute=at_minute,
        )
        return order

    def visitor_query(self, location_id: str, *, at_minute: int = 0) -> VisitorQuery:
        loc = self.locations.get(location_id)
        pause = self.active_read_pause(location_id, at_minute)
        rack_id = self.active_rack.get(location_id)
        rack = self.racks.get(rack_id) if rack_id else None
        if rack is None:
            for candidate in self.racks.values():
                if candidate.location_id == location_id and candidate.kind == "original":
                    rack = candidate
                    rack_id = candidate.rack_id
                    break

        if pause is not None:
            return VisitorQuery(
                location_id=location_id,
                at_minute=at_minute,
                queried_at=self.clock(),
                direction=None,
                target_hall=None,
                effective_serial=None,
                effective_revision=None,
                rack_id=rack_id,
                readable=False,
                source="read_pause",
                reason=f"brief read stop {pause.pause_id} active",
            )

        if rack is None or not rack.mounted_serial:
            return VisitorQuery(
                location_id=location_id,
                at_minute=at_minute,
                queried_at=self.clock(),
                direction=None,
                target_hall=None,
                effective_serial=None,
                effective_revision=None,
                rack_id=rack_id,
                readable=True,
                source="none",
                reason="no mounted direction sign",
            )

        content = self.content.get(rack.mounted_serial)
        arrow = content.arrow if content is not None else None
        return VisitorQuery(
            location_id=location_id,
            at_minute=at_minute,
            queried_at=self.clock(),
            direction=arrow.to_dict() if arrow else None,
            target_hall=arrow.target_hall if arrow else None,
            effective_serial=rack.mounted_serial,
            effective_revision=rack.mounted_revision,
            rack_id=rack.rack_id,
            readable=True,
            source="installed_rack",
        )

    def confirm_visitor_change(
        self, location_id: str, *, at_minute: int, confirmed_by: str = "来客查牌入口"
    ) -> Dict[str, Any]:
        query = self.visitor_query(location_id, at_minute=at_minute)
        confirmation = query.to_dict()
        confirmation["confirmed_by"] = confirmed_by
        for order in reversed(list(self.orders.values())):
            if (
                order.location_id == location_id
                and order.status == "mounted"
                and order.new_serial == query.effective_serial
            ):
                order.visitor_confirmation = confirmation
                break
        self._event(
            "visitor.direction_confirmed",
            f"visitor entry {location_id} sees {query.target_hall} via {query.effective_serial}",
            location_id=location_id,
            serial=query.effective_serial,
            at_minute=at_minute,
            confirmed_by=confirmed_by,
        )
        return confirmation

    def record_guide_observations(
        self, *, at_minute: int, note: str = "装架席记录已启动导览此刻实际指向"
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for tour in self.tours.values():
            revision = None
            if tour.source_serial and tour.source_serial in self.content:
                revision = self.content[tour.source_serial].revision
            obs = GuideObservation(
                observation_id=self._next_id("OBS"),
                tour_id=tour.tour_id,
                at_minute=at_minute,
                observed_at=self.clock(),
                directed_hall=tour.current_hall,
                arrow=tour.directed_arrow.to_dict() if tour.directed_arrow else {},
                source_serial=tour.source_serial or "",
                source_revision=revision,
                note=note,
            )
            self.observations.append(obs)
            out.append(obs.to_dict())
            self._event(
                "guide.observed_direction",
                f"{tour.tour_id} ({tour.guide_name}) actually points to {tour.current_hall} "
                f"via {tour.source_serial}",
                tour_id=tour.tour_id,
                source_serial=tour.source_serial,
                at_minute=at_minute,
            )
        return out

    def trace_receipt(self, receipt_id: str, *, at_minute: int = 0) -> Dict[str, Any]:
        receipt = self._require_receipt(receipt_id)
        req = self._require_request(receipt.request_id)
        return {
            "receipt": receipt.to_dict(),
            "request": req.to_dict(),
            "old_paper_reconstruction": self.release.reconstruct(req.old_serial),
            "candidate_paper_reconstruction": self.release.reconstruct(req.new_serial),
            "current_visitor_query": self.visitor_query(
                receipt.location_id, at_minute=at_minute
            ).to_dict(),
            "install_orders": [
                self.orders[oid].to_dict()
                for oid in receipt.install_order_ids
                if oid in self.orders
            ],
            "timeline": [
                e for e in self.timeline if e["refs"].get("receipt_id") == receipt_id
            ],
        }

    # ------------------------------------------------------------- reporting
    def rack_status(self) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self.racks.values()]

    def timeline_events(self, kinds: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        if kinds is None:
            return list(self.timeline)
        wanted = set(kinds)
        return [e for e in self.timeline if e["kind"] in wanted]

    def snapshot(self) -> Dict[str, Any]:
        return {
            "locations": [l.to_dict() for l in self.locations.values()],
            "racks": self.rack_status(),
            "slots": [s.to_dict() for s in self.slots.values()],
            "pauses": [p.to_dict() for p in self.pauses.values()],
            "requests": [r.to_dict() for r in self.requests.values()],
            "receipts": [r.to_dict() for r in self.receipts.values()],
            "install_orders": [o.to_dict() for o in self.orders.values()],
            "tours": [t.to_dict() for t in self.tours.values()],
            "guide_observations": [o.to_dict() for o in self.observations],
            "content": {k: v.to_dict() for k, v in self.content.items()},
            "active_rack": dict(self.active_rack),
            "timeline": list(self.timeline),
            "release": self.release._snapshot(),
        }
