"""Tests for the temporary exhibition direction-sign replacement workflow."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout

from secureprint.signline.cli import main as cli_main
from secureprint.signline.errors import (
    AttestationMissing,
    ReadStopNotAllowed,
)
from secureprint.signline.scenario import (
    alternate_two_site_profile,
    build_baseline_world,
    build_two_site_world,
    canonical_two_site_profile,
    run_approved_empty_rack_change,
    run_canonical_review,
    run_revocation_and_size_pending,
    run_two_site_profile,
)
from secureprint.signline.models import ArrowSpec, SignContent
from secureprint.signline.service import SignLineService


class BaselineParallelTests(unittest.TestCase):
    def test_old_pickup_verifies_while_same_page_new_sheet_is_active_printer_paper(self):
        svc, world = build_baseline_world()

        self.assertEqual(world["old_setup"]["ticket_id"], "T-0001")
        self.assertTrue(svc.release.validate_ticket("T-0001"))
        self.assertEqual(
            world["page_query"]["job_page_serials_newest_last"],
            ["OLD-SIGN-P1", "NEW-SIGN-P1"],
        )
        self.assertEqual(world["page_query"]["active_serial"], "NEW-SIGN-P1")
        self.assertEqual(
            world["page_query"]["active_physical_state"]["status"], "in_printer"
        )
        self.assertTrue(world["policy"]["decision"].startswith("KEEP_OLD"))
        old_recon = svc.release.reconstruct("OLD-SIGN-P1")
        self.assertEqual(old_recon["status"], "in_cell")
        self.assertEqual(old_recon["confirmed_owner"], "展线装架席")
        # The live pickup slip reserves the cell, but re-validation against the
        # current paper/state still succeeds for its own recipient.
        self.assertTrue(svc.release.validate_ticket("T-0001"))

    def test_old_sign_can_still_be_collected_when_replacement_not_intended(self):
        svc, world = build_baseline_world()
        outcome = svc.collect_old_sign(world["old_setup"]["ticket_id"], present=True)

        self.assertTrue(outcome.delivered)
        self.assertEqual(outcome.sheets, ["OLD-SIGN-P1"])
        received = svc.release.who_received(world["old_setup"]["ticket_id"])
        self.assertTrue(received["delivered"])
        self.assertEqual(received["sheets"], ["OLD-SIGN-P1"])

    def test_approval_cannot_be_granted_without_both_handler_attestations(self):
        svc, world = build_baseline_world()
        with self.assertRaises(AttestationMissing):
            svc.approve_request(world["request_id"], approved_by="馆方")


class ApprovedReplacementStoryTests(unittest.TestCase):
    def test_verified_matching_new_sign_mounts_empty_rack_and_visitor_confirms(self):
        report = run_approved_empty_rack_change()

        receipt = report["receipt"]
        self.assertEqual(receipt["receipt_id"], "HR-0001")
        self.assertEqual(receipt["old_paper"]["serial"], "OLD-A")
        self.assertEqual(receipt["candidate_paper"]["serial"], "NEW-A")
        self.assertEqual(receipt["issued_effective_revision"], "V1-西向旧稿")
        self.assertEqual(
            receipt["approved_replacement_revision"], "V2-东向核准稿"
        )
        self.assertTrue(
            receipt["verification"]["arrow_matches_approved_coordination"]
        )
        self.assertIsNotNone(receipt["old_paper"]["handler_attestation"])
        self.assertIsNotNone(receipt["candidate_paper"]["handler_attestation"])

        order = report["install_order"]
        self.assertEqual(order["status"], "mounted")
        self.assertEqual(order["strategy"], "empty_mount")
        self.assertEqual(order["rack_id"], "RACK-EMPTY-A")

        self.assertEqual(report["visitor_before"]["effective_serial"], "OLD-A")
        self.assertEqual(report["visitor_before"]["target_hall"], "西展厅")
        self.assertEqual(report["visitor_after"]["effective_serial"], "NEW-A")
        self.assertEqual(report["visitor_after"]["target_hall"], "东展厅")
        self.assertEqual(report["visitor_after"]["rack_id"], "RACK-EMPTY-A")
        self.assertEqual(
            report["visitor_confirmation"]["confirmed_by"], "来客查牌入口"
        )

        # The already-running guide is observed against its old evidence and is
        # not silently rewritten by the installation.
        before_obs = report["candidate_box_seen_does_not_change_guide"][
            "guide_observations_before"
        ]
        after_obs = report["guide_observations_after"]
        self.assertEqual(before_obs[0]["directed_hall"], "西展厅")
        self.assertEqual(before_obs[0]["source_serial"], "OLD-A")
        self.assertEqual(after_obs[0]["directed_hall"], "西展厅")
        self.assertEqual(after_obs[0]["source_serial"], "OLD-A")

        # The old original rack was freed only after the new empty-rack mount.
        racks = {r["rack_id"]: r for r in report["racks"]}
        self.assertIsNone(racks["RACK-CURRENT-A"]["mounted_serial"])
        self.assertEqual(racks["RACK-EMPTY-A"]["mounted_serial"], "NEW-A")


class RevocationAndRackSizeTests(unittest.TestCase):
    def test_revoking_only_approval_keeps_old_and_restored_receipt_size_pends(self):
        report = run_revocation_and_size_pending()

        self.assertEqual(report["revoked_approval_request_ids"], ["REQ-0001"])
        kept = report["same_application_after_revoke"]
        self.assertEqual(kept["status"], "kept_old")
        self.assertIn("revoked", kept["reason"])

        self.assertEqual(
            report["visitor_after_revoke"]["effective_serial"], "OLD-C"
        )
        self.assertEqual(report["visitor_after_revoke"]["target_hall"], "西展厅")
        self.assertTrue(report["old_pickup_ticket_valid_after_revoke"])
        self.assertEqual(report["old_rack_still_mounted"], "OLD-C")

        pending = report["pending_size_order"]
        self.assertEqual(pending["status"], "pending_rack")
        self.assertEqual(pending["strategy"], "size_gate")
        self.assertEqual(pending["rack_id"], "RACK-SIZE-REJECT-C")
        self.assertIn("A2", pending["reason"])
        self.assertEqual(pending["details"]["accepted_sizes"], ["A1"])
        self.assertTrue(pending["details"]["receipt_retained"])

        self.assertEqual(
            report["visitor_after_size_pending"]["effective_serial"], "OLD-C"
        )
        self.assertEqual(
            {o["tour_id"]: o["directed_hall"] for o in report["guide_observations"]},
            {"TOUR-C-1": "西展厅", "TOUR-C-2": "南中庭"},
        )
        self.assertEqual(report["side_rack_unchanged"]["mounted_serial"], "OLD-C-SIDE")

    def test_revocation_is_scoped_to_the_named_job_approval(self):
        svc = SignLineService(clock=lambda: "2026-12-04T10:00:00+08:00")
        svc.add_location("L1", "一处", "LINE", read_stop_allowed=True)
        svc.add_rack("R1", "L1", ["A2"])
        svc.add_handover_box("B1")
        old = SignContent(
            "O1", "JOB-TARGET", 1, "V1", ArrowSpec("A", "→", "east", "东厅"), "A2", "h", "old"
        )
        setup = svc.create_old_rack_sign(
            location_id="L1", rack_id="R1", job_id="JOB-TARGET",
            custodian="C1", serial="O1", content=old,
        )
        new = SignContent(
            "N1", "JOB-TARGET", 1, "V2", ArrowSpec("A", "→", "east", "东厅"), "A2", "h2", "new"
        )
        svc.register_printing_paper("N1", "JOB-TARGET", 1, new)
        svc.verify_and_box_candidate("N1", "B1")
        req = svc.open_request(
            line_id="LINE", location_id="L1", job_id="JOB-TARGET", page_no=1,
            old_serial="O1", new_serial="N1", old_revision="V1", new_revision="V2",
            approved_arrow=old.arrow, new_arrow=new.arrow, size="A2", reason="x",
        )
        svc.submit_handler_attestation(
            req.request_id, actor_id="a", actor_name="旧", role="old_handler", statement="s"
        )
        svc.submit_handler_attestation(
            req.request_id, actor_id="b", actor_name="新", role="new_handler", statement="s"
        )
        svc.approve_request(req.request_id, approved_by="馆方")

        # A second, unrelated approved chain must not be touched.
        other = svc.open_request(
            line_id="LINE", location_id="L1", job_id="JOB-OTHER", page_no=1,
            old_serial="O2", new_serial="N2", old_revision="V1", new_revision="V2",
            approved_arrow=old.arrow, new_arrow=new.arrow, size="A2", reason="other",
        )
        other.status = "approved"
        other.approval_id = "APR-OTHER"

        revoked = svc.revoke_job_approvals(
            "JOB-TARGET", revoked_by="复核", reason="only this job"
        )
        self.assertEqual(revoked, [req.request_id])
        self.assertEqual(svc.requests[req.request_id].status, "revoked")
        self.assertEqual(svc.requests[other.request_id].status, "approved")
        self.assertTrue(svc.release.validate_ticket(setup["ticket_id"]))


class TwoSiteScheduleTests(unittest.TestCase):
    def test_stop_reuse_strategy_replaces_only_allowed_side_corridor(self):
        report = run_two_site_profile(canonical_two_site_profile(), "stop_reuse_original")

        self.assertEqual(report["summary"]["actual_replacements"], ["SIDE_CORRIDOR"])
        by_location = {o["location_id"]: o for o in report["outcomes"]}
        self.assertTrue(by_location["ENTRY"]["direction_still_old"])
        self.assertEqual(
            by_location["ENTRY"]["order"]["status"], "deferred"
        )
        self.assertTrue(by_location["SIDE_CORRIDOR"]["direction_now_new"])
        self.assertEqual(
            by_location["SIDE_CORRIDOR"]["order"]["status"], "mounted"
        )
        self.assertEqual(
            by_location["SIDE_CORRIDOR"]["visitor_query_at_slot_end"][
                "target_hall"
            ],
            "北展厅",
        )

        racks = {r["rack_id"]: r for r in report["rack_status"]}
        self.assertEqual(racks["RACK-SIDE-OLD"]["mounted_serial"], "SIDE-NEW-V2")
        self.assertEqual(racks["RACK-ENTRY-OLD"]["mounted_serial"], "ENTRY-OLD-V1")
        self.assertIsNone(racks["RACK-SPARE-01"]["mounted_serial"])

        kinds = [e["kind"] for e in report["timeline"]]
        self.assertIn("read_pause.booked", kinds)
        self.assertIn("read_pause.started", kinds)
        self.assertIn("rack.sign_removed", kinds)
        self.assertIn("rack.sign_mounted", kinds)

        obs = {o["tour_id"]: o for o in report["guide_observations"]}
        self.assertEqual(obs["TOUR-ENTRY-07"]["directed_hall"], "东展厅")
        self.assertEqual(obs["TOUR-SIDE-07"]["directed_hall"], "西展厅")
        self.assertEqual(obs["TOUR-SIDE-07"]["source_serial"], "SIDE-OLD-V1")

    def test_spare_strategy_uses_one_spare_and_holds_it_to_slot_end(self):
        report = run_two_site_profile(canonical_two_site_profile(), "spare_no_stop")

        self.assertEqual(report["summary"]["actual_replacements"], ["ENTRY"])
        by_location = {o["location_id"]: o for o in report["outcomes"]}
        self.assertTrue(by_location["ENTRY"]["direction_now_new"])
        self.assertEqual(
            by_location["ENTRY"]["visitor_query_at_slot_end"]["rack_id"],
            "RACK-SPARE-01",
        )
        self.assertTrue(by_location["SIDE_CORRIDOR"]["direction_still_old"])
        self.assertEqual(
            by_location["SIDE_CORRIDOR"]["order"]["status"], "deferred"
        )
        spare = report["summary"]["spare_rack"]
        self.assertEqual(spare["mounted_serial"], "ENTRY-NEW-V2")
        self.assertEqual(spare["occupied_since_minute"], 10)
        self.assertEqual(spare["held_until_minute"], 60)

    def test_alternate_profile_changes_directions_and_rack_ids(self):
        profile = alternate_two_site_profile()
        self.assertEqual(profile["profile_id"], "alternate-north-east-rack-set")
        report = run_two_site_profile(profile, "spare_no_stop")

        self.assertEqual(report["summary"]["actual_replacements"], ["NORTH_GATE"])
        north = next(o for o in report["outcomes"] if o["location_id"] == "NORTH_GATE")
        east = next(o for o in report["outcomes"] if o["location_id"] == "EAST_WING")
        self.assertEqual(north["visitor_query_at_slot_end"]["rack_id"], "RACK-SPARE-B7")
        self.assertEqual(north["visitor_query_at_slot_end"]["target_hall"], "西展厅")
        self.assertEqual(
            north["visitor_query_at_slot_end"]["effective_serial"], "NG-NEW-B4"
        )
        self.assertTrue(east["direction_still_old"])
        self.assertEqual(
            east["visitor_query_at_slot_end"]["effective_serial"], "EW-OLD-C5"
        )
        self.assertEqual(
            east["visitor_query_at_slot_end"]["target_hall"], "北展厅"
        )
        self.assertEqual(report["summary"]["spare_rack"]["rack_id"], "RACK-SPARE-B7")

    def test_entrance_without_read_stop_cannot_reuse_occupied_original_rack(self):
        svc, world = build_two_site_world(canonical_two_site_profile())
        entry = world["sites"][0]
        with self.assertRaises(ReadStopNotAllowed):
            svc.install_from_receipt(
                entry["receipt_id"],
                entry["site"]["old_rack"],
                at_minute=25,
                pause_minutes=5,
                slot_id="SLOT-URGENT-07",
                actor="测试",
            )


class ReviewCliTests(unittest.TestCase):
    def test_review_cli_runs_from_new_job_to_visitor_query(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["review", "--format", "json"])
        self.assertEqual(rc, 0)
        report = json.loads(buf.getvalue())
        self.assertIn("sections", report)
        self.assertEqual(report["key_answers"]["old_pickup_ticket_id"], "T-0001")
        self.assertTrue(report["key_answers"]["old_pickup_ticket_valid_now"])
        self.assertEqual(
            report["key_answers"]["page_query_active_serial"], "NEW-SIGN-P1"
        )

    def test_replay_cli_accepts_alternate_profile(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main([
                "replay", "--profile", "alternate",
                "--strategy", "spare_no_stop", "--format", "json",
            ])
        self.assertEqual(rc, 0)
        report = json.loads(buf.getvalue())
        self.assertEqual(report["profile_id"], "alternate-north-east-rack-set")
        self.assertEqual(report["summary"]["actual_replacements"], ["NORTH_GATE"])

    def test_canonical_review_helper_is_json_serializable(self):
        report = run_canonical_review()
        text = json.dumps(report, ensure_ascii=False)
        self.assertIn("NEW-SIGN-P1", text)
        self.assertIn("RACK-SPARE-B7", text)


if __name__ == "__main__":
    unittest.main()
