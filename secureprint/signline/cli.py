#!/usr/bin/env python3
"""Local reviewer entry point for the direction-sign replacement workflow.

Examples::

    python3 -m secureprint.signline review
    python3 -m secureprint.signline review --format json --output report.json
    python3 -m secureprint.signline replay --profile alternate \\
        --strategy spare_no_stop
    python3 -m secureprint.signline baseline
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from .scenario import (
    alternate_two_site_profile,
    canonical_two_site_profile,
    run_approved_empty_rack_change,
    run_canonical_review,
    run_initial_parallel_check,
    run_two_site_profile,
)


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)


def _write_or_print(text: str, output: Optional[str]) -> None:
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
        print(f"written {path}", file=sys.stderr)
    print(text)


def _render_baseline(section: Dict[str, Any]) -> str:
    lines = [
        "## 初始提交工作树：取件与备印并行",
        f"初始提交: {section['initial_git_commit']}",
        section["parallel_finding"],
        f"旧牌取件号: {section['old_pickup_ticket_id']}；"
        f"此刻可验证: {section['old_pickup_ticket_valid']}",
        f"页查询活动纸张: {section['page_query_active_serial']} "
        f"({section['page_query_active_status']})",
        f"无批准时策略: {section['policy_without_approval']['decision']} "
        f"- {section['policy_without_approval']['reason']}",
        "旧牌无意替换时仍可领走: "
        f"ticket={section['old_sign_collectible_without_replacement']['ticket_id']}, "
        f"delivered={section['old_sign_collectible_without_replacement']['delivered']}, "
        f"sheets={section['old_sign_collectible_without_replacement']['sheets']}",
    ]
    return "\n".join(lines)


def _render_change(section: Dict[str, Any]) -> str:
    receipt = section["receipt"]
    order = section["install_order"]
    before = section["visitor_before"]
    after = section["visitor_after"]
    lines = [
        "## 已核新牌 / 图向匹配 / 空架短暂停读 -> 来客入口确认",
        f"交接回单: {receipt['receipt_id']}；批准: {receipt['approval_id']}",
        f"原纸: {receipt['old_paper']['serial']} ({receipt['old_paper']['revision']}) "
        f"取件号 {receipt['old_paper']['pickup_ticket_id']}",
        f"候用纸: {receipt['candidate_paper']['serial']} "
        f"({receipt['candidate_paper']['revision']})",
        f"回单开具时有效版: {receipt['issued_effective_revision']}；"
        f"批准替换版: {receipt['approved_replacement_revision']}",
        f"装架单: {order['order_id']} status={order['status']} "
        f"strategy={order['strategy']} rack={order['rack_id']}",
        f"装架前来客查询: {before['effective_serial']} -> "
        f"{before['direction']['target_hall'] if before['direction'] else None}",
        f"装架后来客查询: {after['effective_serial']} -> "
        f"{after['direction']['glyph']}{after['direction']['target_hall']} "
        f"rack={after['rack_id']}",
        f"入口确认: {section['visitor_confirmation']['confirmed_by']} "
        f"at_minute={section['visitor_confirmation']['at_minute']}",
        "箱中新牌阶段导览观察:",
    ]
    for obs in section["candidate_box_seen_does_not_change_guide"][
        "guide_observations_before"
    ]:
        lines.append(
            f"  - {obs['tour_id']} 实际指向 {obs['directed_hall']} "
            f"[{obs['arrow'].get('glyph')}{obs['arrow'].get('target_hall')}] "
            f"证据纸 {obs['source_serial']} ({obs['source_revision']})"
        )
    lines.append("装架后已启动导览观察:")
    for obs in section["guide_observations_after"]:
        lines.append(
            f"  - {obs['tour_id']} 实际指向 {obs['directed_hall']} "
            f"[{obs['arrow'].get('glyph')}{obs['arrow'].get('target_hall')}] "
            f"证据纸 {obs['source_serial']} ({obs['source_revision']})"
        )
    return "\n".join(lines)


def _render_revocation(section: Dict[str, Any]) -> str:
    kept = section["same_application_after_revoke"]
    pending = section["pending_size_order"]
    lines = [
        "## 撤认可后同一申请保留旧牌；恢复同一张回单后尺寸不符 -> 待装",
        f"撤回的认可请求: {section['revoked_approval_request_ids']}",
        f"撤认可后同一申请单: {kept['order_id']} status={kept['status']}；{kept['reason']}",
        f"撤认可后入口查询: {section['visitor_after_revoke']['effective_serial']} -> "
        f"{section['visitor_after_revoke']['target_hall']}；"
        f"旧取件号仍可验证={section['old_pickup_ticket_valid_after_revoke']}",
        f"旧架仍占: {section['old_rack_still_mounted']}",
        f"恢复同一回单后换拒收尺寸支架: {pending['order_id']} "
        f"status={pending['status']}；{pending['reason']}",
        f"待装期间入口仍为: {section['visitor_after_size_pending']['effective_serial']} -> "
        f"{section['visitor_after_size_pending']['target_hall']}",
        "已有导览方向留证:",
    ]
    for obs in section["guide_observations"]:
        lines.append(
            f"  - {obs['tour_id']} -> {obs['directed_hall']} "
            f"via {obs['source_serial']} ({obs['source_revision']})"
        )
    return "\n".join(lines)


def _render_two_site(title: str, report: Dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        f"## {title}",
        f"profile={report['profile_id']} strategy={report['strategy']} "
        f"slot={report['slot']['slot_id']}",
        f"实际换成: {summary['actual_replacements'] or '无'}",
        "仍沿用旧牌的方向:",
    ]
    for item in summary["still_old_directions"]:
        direction = item["direction"] or {}
        lines.append(
            f"  - {item['location_id']}: {item['effective_serial']} "
            f"{direction.get('glyph', '')}{direction.get('target_hall', '')} "
            f"rack={item['rack_id']}"
        )
    lines.append("订单明细:")
    for outcome in report["outcomes"]:
        order = outcome["order"]
        q = outcome["visitor_query_at_slot_end"]
        direction = q["direction"] or {}
        lines.append(
            f"  - {outcome['location_id']}({outcome['location_name']}): "
            f"{order['order_id']} {order['status']}/{order['strategy']} -> "
            f"{q['effective_serial']} {direction.get('glyph', '')}{direction.get('target_hall', '')} "
            f"rack={q['rack_id']}"
        )
        if order.get("reason"):
            lines.append(f"      reason: {order['reason']}")
    spare = summary["spare_rack"]
    lines.append(
        f"备用架 {spare['rack_id']}: mounted={spare['mounted_serial']} "
        f"occupied_since={spare['occupied_since_minute']} "
        f"held_until={spare['held_until_minute']} min"
    )
    occupancy = report.get("rack_occupancy") or {}
    if occupancy:
        lines.append("架位占用/释放时刻（相对时隙起点，分钟）:")
        for event in occupancy.get("events", []):
            lines.append(
                f"  - t={event['at_minute']:>2} {event['kind']:<22} "
                f"{event['rack_id']} {event['serial'] or ''}"
            )
    lines.append("导览观察:")
    for obs in report["guide_observations"]:
        lines.append(
            f"  - {obs['tour_id']} 实际指去 {obs['directed_hall']} "
            f"via {obs['source_serial']}"
        )
    return "\n".join(lines)


def render_canonical_text(report: Dict[str, Any]) -> str:
    ka = report["key_answers"]
    sections = report["sections"]
    lines = [
        "地方展馆临时展线方向牌：复核人本地端到端入口",
        "=" * 72,
        f"旧取件号 {ka['old_pickup_ticket_id']} 验证={ka['old_pickup_ticket_valid_now']}；"
        f"页查询活动纸张={ka['page_query_active_serial']} "
        f"({ka['page_query_active_status']})",
        f"统一规则: {ka['policy_rule']}",
        "",
        _render_baseline(sections["initial_parallel"]),
        "",
        _render_change(sections["approved_empty_rack_change"]),
        "",
        _render_revocation(sections["revocation_restore_size_pending"]),
        "",
        _render_two_site("两处急改：先约停读再复用原架（选定方案）",
                         sections["canonical_two_site_stop_reuse"]),
        "",
        _render_two_site("对照：借唯一备用架无停读",
                         sections["canonical_two_site_spare_borrow"]),
        "",
        _render_two_site("另一 Git 工作树换一组方向/架号：备用架方案",
                         sections["alternate_directions_and_racks"]),
        "",
        "完成。完整结构化结果可用 --format json 获取。",
    ]
    return "\n".join(lines)


def render_replay_text(report: Dict[str, Any]) -> str:
    title = (
        f"重跑 {report['profile_id']} / {report['strategy']}"
    )
    return _render_two_site(title, report)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _run_review(args: argparse.Namespace) -> int:
    report = run_canonical_review()
    text = _json(report) if args.format == "json" else render_canonical_text(report)
    _write_or_print(text, args.output)
    return 0


def _run_replay(args: argparse.Namespace) -> int:
    profile = (
        alternate_two_site_profile()
        if args.profile == "alternate"
        else canonical_two_site_profile()
    )
    report = run_two_site_profile(profile, args.strategy)
    text = _json(report) if args.format == "json" else render_replay_text(report)
    _write_or_print(text, args.output)
    return 0


def _run_baseline(args: argparse.Namespace) -> int:
    report = run_initial_parallel_check()
    text = _json(report) if args.format == "json" else _render_baseline(report)
    _write_or_print(text, args.output)
    return 0


def _run_trace(args: argparse.Namespace) -> int:
    story = run_approved_empty_rack_change()
    if args.format == "json":
        text = _json(story["trace"])
    else:
        text = _render_change(story)
        text += "\n\n可查回单 trace 已包含原纸/候用纸还原、当前来客查询、装架单与回单时间线。"
    _write_or_print(text, args.output)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m secureprint.signline",
        description="Direction-sign replacement review and installation workflow.",
    )
    sub = parser.add_subparsers(dest="command")

    review = sub.add_parser("review", help="run the full reviewer end-to-end story")
    review.add_argument("--format", choices=["text", "json"], default="text")
    review.add_argument("--output", help="write report to this file")
    review.set_defaults(func=_run_review)

    replay = sub.add_parser("replay", help="replay a two-site slot with a profile")
    replay.add_argument("--profile", choices=["canonical", "alternate"], default="canonical")
    replay.add_argument(
        "--strategy",
        choices=["stop_reuse_original", "spare_no_stop"],
        default="stop_reuse_original",
    )
    replay.add_argument("--format", choices=["text", "json"], default="text")
    replay.add_argument("--output", help="write report to this file")
    replay.set_defaults(func=_run_replay)

    baseline = sub.add_parser("baseline", help="show initial pickup/backup parallel state")
    baseline.add_argument("--format", choices=["text", "json"], default="text")
    baseline.add_argument("--output", help="write report to this file")
    baseline.set_defaults(func=_run_baseline)

    trace = sub.add_parser("trace", help="trace original paper, candidate paper and effective revision")
    trace.add_argument("--format", choices=["text", "json"], default="text")
    trace.add_argument("--output", help="write report to this file")
    trace.set_defaults(func=_run_trace)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is None:
        args = parser.parse_args(["review", *list(argv or [])])
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
