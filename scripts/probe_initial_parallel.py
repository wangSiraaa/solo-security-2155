#!/usr/bin/env python3
"""Probe the *initial commit* pickup/backup-print parallel state.

Run against the separate initial-commit worktree, for example::

    PYTHONPATH=/workspace/.worktrees/initial \\
        python3 /workspace/scripts/probe_initial_parallel.py

The script intentionally uses only the original ``secureprint`` kernel that is
present in commit 2fa8cb9; it does not import the later sign-line extension.
"""

from __future__ import annotations

import json

from secureprint import ReleaseService


def main() -> None:
    svc = ReleaseService(clock=lambda: "2026-12-04T10:00:00+08:00")
    svc.add_cell("RACK-OLD-P1", owner="展线装架席")
    svc.sign_commitment("展线装架席", "EXH-LINE-01", in_person=True)
    svc.submit_job("EXH-LINE-01", "展线装架席", pages=1, in_person=True)

    # The approved current sign is one fully reconstructed physical sheet in
    # its locked rack/cell and has a real pickup number.
    svc.place_confirmed_sheet(
        "OLD-SIGN-P1", "EXH-LINE-01", 1, "展线装架席", "RACK-OLD-P1"
    )
    old_slip = svc.sign_claim("展线装架席")

    # A second physical sheet with the same job/page is merely registered at
    # the printer mouth: no face verification, no cell receipt yet.
    svc.register_sheet("NEW-SIGN-P1", "EXH-LINE-01", 1)

    payload = {
        "initial_commit": "2fa8cb956bdc35c753b2b1b5f3ba5e3228ca6863",
        "job_page_serials": svc.job("EXH-LINE-01")["page_serials"],
        "old_pickup_ticket": old_slip.ticket_id,
        "old_ticket_valid": svc.validate_ticket(old_slip.ticket_id),
        "old_ticket": svc.ticket(old_slip.ticket_id),
        "old_sheet": svc.reconstruct("OLD-SIGN-P1"),
        "new_sheet": svc.reconstruct("NEW-SIGN-P1"),
        "page_query_for_committed_recipient": svc.active_sheet_for_page(
            "展线装架席", 1
        ),
        "cells": svc.cells(),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
