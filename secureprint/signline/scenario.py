"""Deterministic end-to-end sign-line scenarios for the reviewer entry point.

Every scenario uses a fixed clock and explicit serial/rack/direction ids so the
same run can be replayed in another Git worktree with another profile.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

from .models import ArrowSpec, SignContent
from .service import SignLineService

FIXED_AT = "2026-12-04T10:00:00+08:00"
SLOT_START = "2026-12-04T10:00:00+08:00"
SLOT_END = "2026-12-04T11:00:00+08:00"


def fixed_clock() -> str:
    return FIXED_AT


def arrow(code: str, glyph: str, direction: str, hall: str) -> ArrowSpec:
    return ArrowSpec(code=code, glyph=glyph, direction=direction, target_hall=hall)


# ---------------------------------------------------------------------------
# Initial commit / parallel pickup and printer backup
# ---------------------------------------------------------------------------
def build_baseline_world() -> Tuple[SignLineService, Dict[str, Any]]:
    svc = SignLineService(clock=fixed_clock)
    svc.add_location("PAGE-1", "一页方向牌取件格", "T-LINE-01", read_stop_allowed=False)
    svc.add_rack("RACK-OLD-P1", "PAGE-1", ["A2"], kind="original", label="妥当入格的旧牌架")

    job_id = "EXH-LINE-01"
    custodian = "展线装架席"
    old_serial = "OLD-SIGN-P1"
    new_serial = "NEW-SIGN-P1"
    old_arrow = arrow("ARROW-EAST", "→", "east", "东展厅")
    new_arrow = arrow("ARROW-EAST", "→", "east", "东展厅")

    old_content = SignContent(
        serial=old_serial,
        job_id=job_id,
        page_no=1,
        revision="V1-馆方已批准旧稿",
        arrow=old_arrow,
        size="A2",
        artwork_hash="sha256:old-v1-approved",
        prepared_by="印牌台-林验",
    )
    old_setup = svc.create_old_rack_sign(
        location_id="PAGE-1",
        rack_id="RACK-OLD-P1",
        job_id=job_id,
        custodian=custodian,
        serial=old_serial,
        content=old_content,
    )

    new_content = SignContent(
        serial=new_serial,
        job_id=job_id,
        page_no=1,
        revision="V2-打印机口同页新张",
        arrow=new_arrow,
        size="A2",
        artwork_hash="sha256:new-v2-printer-mouth",
        prepared_by="打印机口-备印位",
    )
    svc.register_printing_paper(new_serial, job_id, 1, new_content)

    # A request record exists but has no museum approval at this moment.
    request = svc.open_request(
        line_id="T-LINE-01",
        location_id="PAGE-1",
        job_id=job_id,
        page_no=1,
        old_serial=old_serial,
        new_serial=new_serial,
        old_revision=old_content.revision,
        new_revision=new_content.revision,
        approved_arrow=old_arrow,
        new_arrow=new_arrow,
        size="A2",
        reason="同页新张可能是新稿，也可能只是机口备印；馆方尚未批准替补",
    )

    page = svc.page_query(custodian, 1, old_ticket_id=old_setup["ticket_id"])
    policy = svc.policy_for_request(request.request_id)
    return svc, {
        "job_id": job_id,
        "custodian": custodian,
        "old_serial": old_serial,
        "new_serial": new_serial,
        "old_rack": "RACK-OLD-P1",
        "old_setup": old_setup,
        "request_id": request.request_id,
        "page_query": page,
        "policy": policy,
        "old_reconstruction": svc.release.reconstruct(old_serial),
        "new_reconstruction": svc.release.reconstruct(new_serial),
    }


def run_initial_parallel_check() -> Dict[str, Any]:
    svc, world = build_baseline_world()
    old_ticket_id = world["old_setup"]["ticket_id"]

    # The old sign is intentionally still collectible when no substitution is
    # approved: a second, isolated world performs the actual hand-over.
    collect_svc, collect_world = build_baseline_world()
    collected = collect_svc.collect_old_sign(
        collect_world["old_setup"]["ticket_id"], present=True
    )
    received = collect_svc.release.who_received(collect_world["old_setup"]["ticket_id"])

    return {
        "question": "新牌还在打印时，旧取件号能否验证？页查询的活动纸张是哪张？",
        "initial_git_commit": "2fa8cb956bdc35c753b2b1b5f3ba5e3228ca6863",
        "parallel_finding": (
            "初始内核把工单接令、实纸两面/回执、落格签认作为独立事件。"
            "旧牌 OLD-SIGN-P1 已两面确认并落入 RACK-OLD-P1，T-0001 仍可验证；"
            "同工单同页的 NEW-SIGN-P1 仅正常登记为 in_printer。"
            "Job.active_serial 按页号返回最新未失效实纸，因此页查询活动纸张是 NEW-SIGN-P1，"
            "但这只是工单页的最新物理张，不能使旧取件号失效，也不能承接旧凭件。"
        ),
        "old_pickup_ticket_id": old_ticket_id,
        "old_pickup_ticket_valid": svc.release.validate_ticket(old_ticket_id),
        "old_ticket": svc.release.ticket(old_ticket_id),
        "page_query_active_serial": world["page_query"]["active_serial"],
        "page_query_active_status": world["page_query"]["active_physical_state"]["status"],
        "page_query": world["page_query"],
        "policy_without_approval": world["policy"],
        "old_reconstruction": world["old_reconstruction"],
        "new_reconstruction": world["new_reconstruction"],
        "old_sign_collectible_without_replacement": {
            "ticket_id": collected.ticket_id,
            "delivered": collected.delivered,
            "sheets": collected.sheets,
            "ledger_who_received": received,
        },
        "timeline": svc.timeline,
    }


# ---------------------------------------------------------------------------
# Approved, verified, arrow-matched empty-rack change + visitor confirmation
# ---------------------------------------------------------------------------
def run_approved_empty_rack_change() -> Dict[str, Any]:
    svc = SignLineService(clock=fixed_clock)
    line_id = "T-LINE-08"
    location_id = "GATE-A"
    svc.add_location(location_id, "换线入口", line_id, read_stop_allowed=True)
    svc.add_slot("SLOT-A", SLOT_START, SLOT_END, 60)
    svc.add_rack("RACK-CURRENT-A", location_id, ["A2"], kind="original", label="现行原架")
    svc.add_rack("RACK-EMPTY-A", location_id, ["A2"], kind="empty", label="既有空架")
    svc.add_handover_box("BOX-A")

    old_arrow = arrow("ARROW-WEST", "←", "west", "西展厅")
    new_arrow = arrow("ARROW-EAST", "→", "east", "东展厅")
    old_content = SignContent(
        "OLD-A", "JOB-A", 1, "V1-西向旧稿", old_arrow, "A2",
        "sha256-old-a", "旧牌经手人-周明",
    )
    old_setup = svc.create_old_rack_sign(
        location_id=location_id,
        rack_id="RACK-CURRENT-A",
        job_id="JOB-A",
        custodian="装架席-A组",
        serial="OLD-A",
        content=old_content,
    )

    new_content = SignContent(
        "NEW-A", "JOB-A", 1, "V2-东向核准稿", new_arrow, "A2",
        "sha256-new-a", "新张经手人-林晓",
    )
    svc.register_printing_paper("NEW-A", "JOB-A", 1, new_content)
    svc.verify_and_box_candidate("NEW-A", "BOX-A", verifier="印牌台-孟台")

    req = svc.open_request(
        line_id=line_id,
        location_id=location_id,
        job_id="JOB-A",
        page_no=1,
        old_serial="OLD-A",
        new_serial="NEW-A",
        old_revision=old_content.revision,
        new_revision=new_content.revision,
        approved_arrow=new_arrow,
        new_arrow=new_arrow,
        size="A2",
        reason="临时展线改向东展厅；新稿已核好且图向匹配本次批准配合",
    )
    svc.submit_handler_attestation(
        req.request_id,
        actor_id="HANDLER-OLD-A-01",
        actor_name="周明",
        role="old_handler",
        statement="我提交 OLD-A / V1 的旧牌经手认可：张号、版次与现架一致。",
    )
    svc.submit_handler_attestation(
        req.request_id,
        actor_id="HANDLER-NEW-A-02",
        actor_name="林晓",
        role="new_handler",
        statement="我提交 NEW-A / V2 的新张经手认可：纸面、图向与尺寸已核。",
    )
    svc.approve_request(req.request_id, approved_by="馆方复核人-许砚")
    receipt = svc.issue_handover_receipt(
        req.request_id,
        old_pickup_ticket_id=old_setup["ticket_id"],
        issued_by="印牌台-孟台",
    )
    svc.mark_candidate_seen_in_box(receipt.receipt_id, observer="交接席-箱检员")

    svc.add_guide_tour(
        "TOUR-A-01",
        line_id=line_id,
        guide_name="导览员-阿岚",
        started_at="2026-12-04T09:20:00+08:00",
        current_hall="西展厅",
        arrow=old_arrow,
        source_location_id=location_id,
        source_serial="OLD-A",
        route=["西展厅", "中厅", "东展厅"],
    )
    before_query = svc.visitor_query(location_id, at_minute=0).to_dict()
    guide_before = svc.record_guide_observations(at_minute=0, note="换线前已启动导览的实际指向")

    order = svc.install_from_receipt(
        receipt.receipt_id,
        "RACK-EMPTY-A",
        at_minute=10,
        pause_minutes=2,
        slot_id="SLOT-A",
        actor="装架席-阿架",
        note="既有空架换线，允许短暂停读",
    )
    confirmation = svc.confirm_visitor_change(location_id, at_minute=12)
    after_query = svc.visitor_query(location_id, at_minute=12).to_dict()
    guide_after = svc.record_guide_observations(
        at_minute=12, note="装架后记录已启动导览；运行中的导览不被系统自动改线"
    )
    trace = svc.trace_receipt(receipt.receipt_id, at_minute=12)

    return {
        "story": "approved_verified_arrow_matched_empty_rack_change",
        "request": req.to_dict(),
        "receipt": receipt.to_dict(),
        "old_pickup_ticket": old_setup["ticket"],
        "candidate_box_seen_does_not_change_guide": {
            "visitor_before_install": before_query,
            "guide_observations_before": guide_before,
            "rule": "交接席看到箱中新牌时，导览和来客入口仍报旧牌",
        },
        "install_order": order.to_dict(),
        "visitor_confirmation": confirmation,
        "visitor_before": before_query,
        "visitor_after": after_query,
        "guide_observations_after": guide_after,
        "trace": trace,
        "racks": svc.rack_status(),
        "timeline": svc.timeline,
    }


# ---------------------------------------------------------------------------
# Revoke only the new job's approval -> repeat keeps old; restore receipt and
# try a rack that rejects the size -> pending installation record.
# ---------------------------------------------------------------------------
def run_revocation_and_size_pending() -> Dict[str, Any]:
    svc = SignLineService(clock=fixed_clock)
    line_id = "T-LINE-09"
    location_id = "GATE-C"
    side_location = "SIDE-C"
    svc.add_location(location_id, "复核入口", line_id, read_stop_allowed=True)
    svc.add_location(side_location, "复核侧廊", line_id, read_stop_allowed=True)
    svc.add_slot("SLOT-C", SLOT_START, SLOT_END, 60)
    svc.add_rack("RACK-CURRENT-C", location_id, ["A2"], kind="original", label="现用 A2 原架")
    bad_rack = svc.add_rack(
        "RACK-SIZE-REJECT-C",
        location_id,
        ["A1"],
        kind="original",
        label="现用但只收 A1 的支架",
    )
    # The rejecting fixture is itself occupied by another current line sign.
    bad_rack.mounted_serial = "OTHER-A1-SIGN"
    bad_rack.mounted_revision = "V0-他线 A1"
    svc.add_rack("RACK-SIDE-C", side_location, ["A2"], kind="original", label="侧廊旧架")
    svc.add_handover_box("BOX-C")
    svc.add_handover_box("BOX-C-SIDE")

    old_arrow = arrow("ARROW-WEST", "←", "west", "西展厅")
    new_arrow = arrow("ARROW-NORTH", "↑", "north", "北展厅")
    side_arrow = arrow("ARROW-SOUTH", "↓", "south", "南中庭")

    old_content = SignContent(
        "OLD-C", "JOB-C", 1, "V1-入口西向旧稿", old_arrow, "A2",
        "sha256-old-c", "旧牌经手人-周明",
    )
    old_setup = svc.create_old_rack_sign(
        location_id=location_id,
        rack_id="RACK-CURRENT-C",
        job_id="JOB-C",
        custodian="装架席-C入口组",
        serial="OLD-C",
        content=old_content,
    )

    side_content = SignContent(
        "OLD-C-SIDE", "JOB-C-SIDE", 1, "V1-侧廊南向旧稿", side_arrow, "A2",
        "sha256-old-c-side", "侧廊旧牌经手人-孙侧",
    )
    side_setup = svc.create_old_rack_sign(
        location_id=side_location,
        rack_id="RACK-SIDE-C",
        job_id="JOB-C-SIDE",
        custodian="装架席-C侧廊组",
        serial="OLD-C-SIDE",
        content=side_content,
    )

    new_content = SignContent(
        "NEW-C", "JOB-C", 1, "V2-入口北向新稿", new_arrow, "A2",
        "sha256-new-c", "新张经手人-林晓",
    )
    svc.register_printing_paper("NEW-C", "JOB-C", 1, new_content)
    svc.verify_and_box_candidate("NEW-C", "BOX-C", verifier="印牌台-孟台")

    req = svc.open_request(
        line_id=line_id,
        location_id=location_id,
        job_id="JOB-C",
        page_no=1,
        old_serial="OLD-C",
        new_serial="NEW-C",
        old_revision=old_content.revision,
        new_revision=new_content.revision,
        approved_arrow=new_arrow,
        new_arrow=new_arrow,
        size="A2",
        reason="同一申请的撤认可/恢复/换支架复核",
    )
    svc.submit_handler_attestation(
        req.request_id, actor_id="H-OLD-C", actor_name="周明", role="old_handler",
        statement="OLD-C 旧牌经手认可真实提交。",
    )
    svc.submit_handler_attestation(
        req.request_id, actor_id="H-NEW-C", actor_name="林晓", role="new_handler",
        statement="NEW-C 新牌经手认可真实提交。",
    )
    svc.approve_request(req.request_id, approved_by="馆方复核人-许砚")
    receipt = svc.issue_handover_receipt(
        req.request_id, old_pickup_ticket_id=old_setup["ticket_id"], issued_by="印牌台-孟台"
    )

    svc.add_guide_tour(
        "TOUR-C-1", line_id=line_id, guide_name="导览员-阿岚",
        started_at="2026-12-04T09:10:00+08:00", current_hall="西展厅",
        arrow=old_arrow, source_location_id=location_id, source_serial="OLD-C",
        route=["西展厅", "中厅"],
    )
    svc.add_guide_tour(
        "TOUR-C-2", line_id=line_id, guide_name="导览员-阿澄",
        started_at="2026-12-04T09:15:00+08:00", current_hall="南中庭",
        arrow=side_arrow, source_location_id=side_location, source_serial="OLD-C-SIDE",
        route=["南中庭", "东环廊"],
    )

    # Revoke only the replacement approval belonging to the new sign's job.
    revoked_ids = svc.revoke_job_approvals(
        "JOB-C", revoked_by="馆方复核人-许砚", reason="新牌所属工单的替补认可被撤回"
    )
    same_application_after_revoke = svc.install_from_receipt(
        receipt.receipt_id, "RACK-CURRENT-C", at_minute=20,
        actor="装架席-阿架",
    )
    query_after_revoke = svc.visitor_query(location_id, at_minute=20).to_dict()
    old_ticket_valid_after_revoke = svc.release.validate_ticket(old_setup["ticket_id"])

    # Restore the same approval chain / same receipt, then point it at a rack
    # that rejects the candidate's size.
    svc.reinstate_request(
        req.request_id, restored_by="馆方复核人-许砚",
        reason="复核确认该回单与双手经手认可仍可恢复",
    )
    pending_order = svc.install_from_receipt(
        receipt.receipt_id, "RACK-SIZE-REJECT-C", at_minute=30,
        actor="装架席-阿架",
    )
    query_after_pending = svc.visitor_query(location_id, at_minute=30).to_dict()
    guide_observations = svc.record_guide_observations(
        at_minute=30, note="待装期间两条已启动导览的方向分别留证"
    )

    return {
        "story": "revoke_keeps_old_then_restore_receipt_size_pending",
        "revoked_approval_request_ids": revoked_ids,
        "request_after_cycle": req.to_dict(),
        "receipt_id": receipt.receipt_id,
        "same_application_after_revoke": same_application_after_revoke.to_dict(),
        "visitor_after_revoke": query_after_revoke,
        "old_pickup_ticket_valid_after_revoke": old_ticket_valid_after_revoke,
        "old_rack_still_mounted": svc.racks["RACK-CURRENT-C"].mounted_serial,
        "pending_size_order": pending_order.to_dict(),
        "visitor_after_size_pending": query_after_pending,
        "side_rack_unchanged": svc.racks["RACK-SIDE-C"].to_dict(),
        "guide_observations": guide_observations,
        "racks": svc.rack_status(),
        "timeline": svc.timeline,
    }


# ---------------------------------------------------------------------------
# Two-site, one shared slot, one spare rack
# ---------------------------------------------------------------------------
def canonical_two_site_profile() -> Dict[str, Any]:
    return {
        "profile_id": "canonical-shared-slot",
        "line_id": "T-LINE-07",
        "slot": {
            "slot_id": "SLOT-URGENT-07",
            "starts_at": SLOT_START,
            "ends_at": SLOT_END,
            "duration_minutes": 60,
        },
        "spare_rack": {
            "rack_id": "RACK-SPARE-01",
            "location_id": "SPARE-POOL",
            "accepted_sizes": ["A2", "A1"],
            "label": "唯一一套备用架",
        },
        "sites": [
            {
                "location_id": "ENTRY",
                "name": "展馆入口",
                "read_stop_allowed": False,
                "job_id": "JOB-ENTRY-07",
                "custodian": "旧牌取件-ENTRY",
                "old_rack": "RACK-ENTRY-OLD",
                "rack_accepted_sizes": ["A2"],
                "old_serial": "ENTRY-OLD-V1",
                "old_revision": "V1-入口东向现行牌",
                "old_arrow": arrow("ARROW-EAST", "→", "east", "东展厅"),
                "old_size": "A2",
                "old_handler": ("HANDLER-OLD-E07", "入口旧牌经手人-周明"),
                "box_id": "BOX-ENTRY-NEW",
                "new_serial": "ENTRY-NEW-V2",
                "new_revision": "V2-入口同图向核改稿",
                "new_arrow": arrow("ARROW-EAST", "→", "east", "东展厅"),
                "new_size": "A2",
                "new_handler": ("HANDLER-NEW-E07", "入口新牌经手人-林晓"),
                "tour_id": "TOUR-ENTRY-07",
                "guide_name": "导览员-阿岚",
                "tour_hall": "东展厅",
            },
            {
                "location_id": "SIDE_CORRIDOR",
                "name": "侧廊",
                "read_stop_allowed": True,
                "job_id": "JOB-SIDE-07",
                "custodian": "旧牌取件-SIDE",
                "old_rack": "RACK-SIDE-OLD",
                "rack_accepted_sizes": ["A2"],
                "old_serial": "SIDE-OLD-V1",
                "old_revision": "V1-侧廊西向现行牌",
                "old_arrow": arrow("ARROW-WEST", "←", "west", "西展厅"),
                "old_size": "A2",
                "old_handler": ("HANDLER-OLD-S07", "侧廊旧牌经手人-孙侧"),
                "box_id": "BOX-SIDE-NEW",
                "new_serial": "SIDE-NEW-V2",
                "new_revision": "V2-侧廊北向改线稿",
                "new_arrow": arrow("ARROW-NORTH", "↑", "north", "北展厅"),
                "new_size": "A2",
                "new_handler": ("HANDLER-NEW-S07", "侧廊新牌经手人-陈廊"),
                "tour_id": "TOUR-SIDE-07",
                "guide_name": "导览员-阿澄",
                "tour_hall": "西展厅",
            },
        ],
    }


def alternate_two_site_profile() -> Dict[str, Any]:
    """A second direction/rack set for the implementation-commit worktree."""
    profile = deepcopy(canonical_two_site_profile())
    profile["profile_id"] = "alternate-north-east-rack-set"
    profile["line_id"] = "T-LINE-12"
    profile["slot"] = {
        "slot_id": "SLOT-URGENT-12",
        "starts_at": "2026-12-04T14:00:00+08:00",
        "ends_at": "2026-12-04T15:00:00+08:00",
        "duration_minutes": 60,
    }
    profile["spare_rack"] = {
        "rack_id": "RACK-SPARE-B7",
        "location_id": "SPARE-POOL-B",
        "accepted_sizes": ["A1", "A2", "A3"],
        "label": "备用架 B7（换组号）",
    }
    profile["sites"] = [
        {
            "location_id": "NORTH_GATE",
            "name": "北门入口",
            "read_stop_allowed": False,
            "job_id": "JOB-NG-12",
            "custodian": "旧牌取件-NG",
            "old_rack": "RACK-NG-ORIG-1",
            "rack_accepted_sizes": ["A1"],
            "old_serial": "NG-OLD-A3",
            "old_revision": "V1-北门南向旧稿",
            "old_arrow": arrow("ARROW-SOUTH", "↓", "south", "南中庭"),
            "old_size": "A1",
            "old_handler": ("HANDLER-OLD-NG12", "北门旧牌经手人-赵旧"),
            "box_id": "BOX-NG-NEW",
            "new_serial": "NG-NEW-B4",
            "new_revision": "V2-北门西向改稿",
            "new_arrow": arrow("ARROW-WEST", "←", "west", "西展厅"),
            "new_size": "A1",
            "new_handler": ("HANDLER-NEW-NG12", "北门新牌经手人-钱新"),
            "tour_id": "TOUR-NG-12",
            "guide_name": "导览员-阿北",
            "tour_hall": "南中庭",
        },
        {
            "location_id": "EAST_WING",
            "name": "东翼侧廊",
            "read_stop_allowed": True,
            "job_id": "JOB-EW-12",
            "custodian": "旧牌取件-EW",
            "old_rack": "RACK-EW-ORIG-2",
            "rack_accepted_sizes": ["A1"],
            "old_serial": "EW-OLD-C5",
            "old_revision": "V1-东翼北向旧稿",
            "old_arrow": arrow("ARROW-NORTH", "↑", "north", "北展厅"),
            "old_size": "A1",
            "old_handler": ("HANDLER-OLD-EW12", "东翼旧牌经手人-李东"),
            "box_id": "BOX-EW-NEW",
            "new_serial": "EW-NEW-D6",
            "new_revision": "V2-东翼东向改稿",
            "new_arrow": arrow("ARROW-EAST", "→", "east", "东环廊"),
            "new_size": "A1",
            "new_handler": ("HANDLER-NEW-EW12", "东翼新牌经手人-周东"),
            "tour_id": "TOUR-EW-12",
            "guide_name": "导览员-阿东",
            "tour_hall": "北展厅",
        },
    ]
    return profile


def build_two_site_world(profile: Dict[str, Any]) -> Tuple[SignLineService, Dict[str, Any]]:
    svc = SignLineService(clock=fixed_clock)
    slot = profile["slot"]
    svc.add_slot(slot["slot_id"], slot["starts_at"], slot["ends_at"], slot["duration_minutes"])
    spare = profile["spare_rack"]
    svc.add_rack(
        spare["rack_id"],
        spare["location_id"],
        spare["accepted_sizes"],
        kind="spare",
        label=spare["label"],
    )

    site_states: List[Dict[str, Any]] = []
    for site in profile["sites"]:
        svc.add_location(
            site["location_id"],
            site["name"],
            profile["line_id"],
            read_stop_allowed=site["read_stop_allowed"],
        )
        svc.add_rack(
            site["old_rack"],
            site["location_id"],
            site["rack_accepted_sizes"],
            kind="original",
            label=f"{site['name']}旧架",
        )
        svc.add_handover_box(site["box_id"])

        old_content = SignContent(
            serial=site["old_serial"],
            job_id=site["job_id"],
            page_no=1,
            revision=site["old_revision"],
            arrow=site["old_arrow"],
            size=site["old_size"],
            artwork_hash=f"sha256:{site['old_serial']}-old",
            prepared_by=site["old_handler"][1],
        )
        old_setup = svc.create_old_rack_sign(
            location_id=site["location_id"],
            rack_id=site["old_rack"],
            job_id=site["job_id"],
            custodian=site["custodian"],
            serial=site["old_serial"],
            content=old_content,
        )

        new_content = SignContent(
            serial=site["new_serial"],
            job_id=site["job_id"],
            page_no=1,
            revision=site["new_revision"],
            arrow=site["new_arrow"],
            size=site["new_size"],
            artwork_hash=f"sha256:{site['new_serial']}-new",
            prepared_by=site["new_handler"][1],
        )
        svc.register_printing_paper(site["new_serial"], site["job_id"], 1, new_content)
        svc.verify_and_box_candidate(
            site["new_serial"], site["box_id"], verifier="印牌台-孟台"
        )

        req = svc.open_request(
            line_id=profile["line_id"],
            location_id=site["location_id"],
            job_id=site["job_id"],
            page_no=1,
            old_serial=site["old_serial"],
            new_serial=site["new_serial"],
            old_revision=site["old_revision"],
            new_revision=site["new_revision"],
            approved_arrow=site["new_arrow"],
            new_arrow=site["new_arrow"],
            size=site["new_size"],
            reason=f"{site['name']}本次急改：图向配合已经馆方批准",
        )
        old_actor_id, old_actor_name = site["old_handler"]
        new_actor_id, new_actor_name = site["new_handler"]
        svc.submit_handler_attestation(
            req.request_id, actor_id=old_actor_id, actor_name=old_actor_name,
            role="old_handler", statement=f"旧张 {site['old_serial']} 经手人真正提交替换认可。",
        )
        svc.submit_handler_attestation(
            req.request_id, actor_id=new_actor_id, actor_name=new_actor_name,
            role="new_handler", statement=f"新张 {site['new_serial']} 经手人真正提交替换认可。",
        )
        svc.approve_request(req.request_id, approved_by="馆方急改值班-许砚")
        receipt = svc.issue_handover_receipt(
            req.request_id,
            old_pickup_ticket_id=old_setup["ticket_id"],
            issued_by="印牌台-孟台",
        )
        svc.mark_candidate_seen_in_box(receipt.receipt_id, observer="交接席-箱检员")
        svc.add_guide_tour(
            site["tour_id"],
            line_id=profile["line_id"],
            guide_name=site["guide_name"],
            started_at=slot["starts_at"].replace("10:00:00", "09:10:00")
            if slot["slot_id"].endswith("07")
            else slot["starts_at"].replace("14:00:00", "13:10:00"),
            current_hall=site["tour_hall"],
            arrow=site["old_arrow"],
            source_location_id=site["location_id"],
            source_serial=site["old_serial"],
            route=[site["tour_hall"], "中厅", "出口"],
        )

        site_states.append(
            {
                "site": site,
                "old_setup": old_setup,
                "request_id": req.request_id,
                "receipt_id": receipt.receipt_id,
                "receipt": receipt.to_dict(),
            }
        )

    world = {"profile": profile, "sites": site_states, "spare_rack_id": spare["rack_id"]}
    return svc, world


def _rack_occupancy_summary(svc: SignLineService) -> Dict[str, Any]:
    """Normalize rack occupy/release events into time intervals."""
    events: List[Dict[str, Any]] = []
    intervals_by_rack: Dict[str, List[Dict[str, Any]]] = {}
    for event in svc.timeline:
        if event["kind"] not in {
            "rack.occupied",
            "rack.sign_mounted",
            "rack.sign_removed",
        }:
            continue
        rack_id = event["refs"].get("rack_id")
        serial = event["refs"].get("serial")
        item = {
            "kind": event["kind"],
            "at_minute": event.get("at_minute"),
            "rack_id": rack_id,
            "serial": serial,
            "detail": event["detail"],
        }
        events.append(item)
        intervals = intervals_by_rack.setdefault(rack_id, [])
        if event["kind"] in {"rack.occupied", "rack.sign_mounted"}:
            intervals.append(
                {
                    "serial": serial,
                    "occupied_from_minute": event.get("at_minute"),
                    "released_at_minute": None,
                }
            )
        elif event["kind"] == "rack.sign_removed":
            for interval in reversed(intervals):
                if (
                    interval["released_at_minute"] is None
                    and interval["serial"] == serial
                ):
                    interval["released_at_minute"] = event.get("at_minute")
                    break
    return {
        "events": events,
        "intervals": [
            {"rack_id": rack_id, "intervals": intervals}
            for rack_id, intervals in intervals_by_rack.items()
        ],
        "current_racks": svc.rack_status(),
        "note": "分钟从本时隙开始计；唯一备用架占用后 held_until_minute=时隙长度，不提前释放",
    }


def execute_two_site_strategy(
    svc: SignLineService, world: Dict[str, Any], strategy: str, *, at_minute: int = 10
) -> Dict[str, Any]:
    profile = world["profile"]
    slot_id = profile["slot"]["slot_id"]
    outcomes: List[Dict[str, Any]] = []

    for state in world["sites"]:
        site = state["site"]
        location_id = site["location_id"]
        receipt_id = state["receipt_id"]
        order = None
        confirmation = None

        if strategy == "stop_reuse_original":
            if not site["read_stop_allowed"]:
                order = svc.defer_installation(
                    receipt_id,
                    strategy=strategy,
                    reason="入口原牌不能停读；本策略只预约停读并复用原架，故该订单保留旧牌",
                    at_minute=at_minute,
                )
            else:
                order = svc.install_from_receipt(
                    receipt_id,
                    site["old_rack"],
                    at_minute=25,
                    pause_minutes=5,
                    slot_id=slot_id,
                    actor="装架席-阿架",
                    note=f"{site['name']}允许在同一个时隙停读一次，复用旧架换牌",
                )
                confirmation = svc.confirm_visitor_change(location_id, at_minute=27)

        elif strategy == "spare_no_stop":
            spare = svc.racks[world["spare_rack_id"]]
            if spare.mounted_serial is not None:
                order = svc.defer_installation(
                    receipt_id,
                    strategy=strategy,
                    reason=(
                        f"唯一备用架 {spare.rack_id} 已被 {spare.mounted_serial} 占用，"
                        f"按规则留到时隙结束（held_until={spare.held_until_minute} min）"
                    ),
                    at_minute=at_minute,
                )
            else:
                order = svc.install_from_receipt(
                    receipt_id,
                    world["spare_rack_id"],
                    at_minute=at_minute,
                    slot_id=slot_id,
                    actor="装架席-阿架",
                    note="借唯一备用架在不能停读的位置连续/无空档换牌；占用后留到时隙结束",
                )
                confirmation = svc.confirm_visitor_change(location_id, at_minute=at_minute + 2)
        else:
            raise ValueError(f"unknown strategy {strategy!r}")

        visitor_after = svc.visitor_query(location_id, at_minute=30).to_dict()
        outcomes.append(
            {
                "location_id": location_id,
                "location_name": site["name"],
                "read_stop_allowed": site["read_stop_allowed"],
                "order": order.to_dict(),
                "visitor_confirmation": confirmation,
                "visitor_query_at_slot_end": visitor_after,
                "direction_still_old": visitor_after["effective_serial"] == site["old_serial"],
                "direction_now_new": visitor_after["effective_serial"] == site["new_serial"],
            }
        )

    guide_observations = svc.record_guide_observations(
        at_minute=30, note="两处急改同一世界时隙结束时，已启动导览的实际方向留证"
    )
    return {
        "profile_id": profile["profile_id"],
        "line_id": profile["line_id"],
        "strategy": strategy,
        "slot": profile["slot"],
        "outcomes": outcomes,
        "guide_observations": guide_observations,
        "rack_occupancy": _rack_occupancy_summary(svc),
        "rack_status": svc.rack_status(),
        "timeline": svc.timeline,
        "summary": {
            "actual_replacements": [
                o["location_id"] for o in outcomes if o["direction_now_new"]
            ],
            "still_old_directions": [
                {
                    "location_id": o["location_id"],
                    "effective_serial": o["visitor_query_at_slot_end"]["effective_serial"],
                    "direction": o["visitor_query_at_slot_end"]["direction"],
                    "rack_id": o["visitor_query_at_slot_end"]["rack_id"],
                }
                for o in outcomes
                if o["direction_still_old"]
            ],
            "spare_rack": svc.racks[world["spare_rack_id"]].to_dict(),
        },
    }


def run_two_site_profile(profile: Dict[str, Any], strategy: str) -> Dict[str, Any]:
    svc, world = build_two_site_world(profile)
    return execute_two_site_strategy(svc, world, strategy)


def run_canonical_review() -> Dict[str, Any]:
    baseline = run_initial_parallel_check()
    approved_change = run_approved_empty_rack_change()
    revocation_size = run_revocation_and_size_pending()
    canonical_stop = run_two_site_profile(canonical_two_site_profile(), "stop_reuse_original")
    canonical_spare = run_two_site_profile(canonical_two_site_profile(), "spare_no_stop")
    alternate_spare = run_two_site_profile(alternate_two_site_profile(), "spare_no_stop")

    return {
        "program": "secureprint.signline.cli review",
        "purpose": "复核人从新工单录入、旧取件号/备印并行查询、批准回单、装架到来客查牌的本地入口",
        "fixed_clock": FIXED_AT,
        "sections": {
            "initial_parallel": baseline,
            "approved_empty_rack_change": approved_change,
            "revocation_restore_size_pending": revocation_size,
            "canonical_two_site_stop_reuse": canonical_stop,
            "canonical_two_site_spare_borrow": canonical_spare,
            "alternate_directions_and_racks": alternate_spare,
        },
        "key_answers": {
            "old_pickup_ticket_id": baseline["old_pickup_ticket_id"],
            "old_pickup_ticket_valid_now": baseline["old_pickup_ticket_valid"],
            "page_query_active_serial": baseline["page_query_active_serial"],
            "page_query_active_status": baseline["page_query_active_status"],
            "policy_rule": (
                "无有效馆方替补认可时保住旧牌和旧取件约；认可且新纸已核实/图向匹配后，"
                "仍须凭回单装架并从来客入口确认，才把有效版切到新纸。"
            ),
            "canonical_stop_replaced": canonical_stop["summary"]["actual_replacements"],
            "canonical_stop_still_old": canonical_stop["summary"]["still_old_directions"],
            "canonical_spare_replaced": canonical_spare["summary"]["actual_replacements"],
            "canonical_spare_still_old": canonical_spare["summary"]["still_old_directions"],
            "alternate_spare_replaced": alternate_spare["summary"]["actual_replacements"],
            "alternate_spare_still_old": alternate_spare["summary"]["still_old_directions"],
        },
    }
