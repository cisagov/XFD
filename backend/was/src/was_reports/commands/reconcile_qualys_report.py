"""Preview or reconcile one uncertain Qualys artifact on a failed WAS report run."""

# Standard Python Libraries
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import sys
from typing import Sequence

# Third-Party Libraries
from lxml.etree import XMLSyntaxError  # nosec B410
from psycopg2 import Error as DatabaseError
from psycopg2.extensions import connection
from requests import RequestException

# First-Party Libraries
from was_reports.data.qualys_reconciliation import (
    ReconciliationState,
    attach_report_id,
    claim_replacement,
    get_reconciliation_state,
)
from was_reports.qualys import report_data
from was_reports.qualys.qualys_client import (
    QualysClient,
    QualysRequest,
    configure_credential_alert,
    create_qualys_client,
    qualys_command,
)
from was_reports.reporting.report_retrieval import report_request_name
from was_reports.utils.database import connect
from was_reports.utils.env import getenv
from was_reports.utils.logging_config import configure_logging, exception_details
from was_reports.utils.qualys_config import load_qualys_credentials_from_environment

LOGGER = logging.getLogger(__name__)


def _replacement_payload(
    client: QualysClient, state: ReconciliationState, name: str, resource_root: Path
) -> str:
    """Verify the target and build the normal artifact payload before consuming intent."""
    target = report_data.get_tag_details(client, state.target_tag, verify_identity=True)
    if state.target_id is not None and str(state.target_id) != target.tag_id:
        raise ValueError("The current Qualys tag ID differs from the saved target ID.")
    template = resource_root / "assets" / "was_report.xml"
    if state.artifact_label == "detail":
        return report_data.build_detail_report_payload(name, target.tag_id, template)
    return report_data.build_webapp_report_payload(name, target.tag_id, template)


def reconcile(
    conn: connection,
    client: QualysClient,
    report_run_id: int,
    artifact_label: str,
    *,
    apply: bool = False,
    replace: bool = False,
    force_replace: bool = False,
    resource_root: Path = Path("/WAS_REPORT_RESOURCES"),
) -> str:
    """Inspect one failed artifact and optionally attach an ID or submit one replacement.

    A successful database claim commits before the create POST. An interruption
    leaves that claim consumed and a subsequent search can recover the remote ID.

    When the Qualys search API returns an incomplete inventory, the standard path
    blocks to prevent attaching the wrong ID. If the operator has visually confirmed
    in the Qualys UI that no matching report exists, force_replace bypasses the
    completeness requirement and proceeds directly to replacement.
    """
    if force_replace and not replace:
        raise ValueError("--force-replace requires --replace.")
    if replace and not apply:
        raise ValueError("Replacement confirmation requires --apply.")
    if artifact_label not in ("detail", "xml") or report_run_id < 1:
        raise ValueError("Select a positive run ID and a detail or xml artifact.")
    state = get_reconciliation_state(conn, report_run_id, artifact_label)
    name = report_request_name(
        state.target_tag, "RUN-{}".format(report_run_id), artifact_label.upper()
    )
    report_format = "PDF" if artifact_label == "detail" else "XML"
    label = f"Run {report_run_id}, tracker {state.tracker_id}, {name} ({report_format})"
    matches = report_data.search_reports(
        client, name, report_format, require_complete=not force_replace
    )
    if len(matches) > 1:
        raise ValueError(
            f"{label} has {len(matches)} exact matches. Review them in Qualys."
        )
    if matches:
        if force_replace:
            raise ValueError(
                f"{label} has a match (ID {matches[0].report_id}) even under relaxed search. "
                f"Remove --force-replace and use --apply to attach it."
            )
        report_id = matches[0].report_id
        if not report_id.isascii() or not report_id.isdecimal() or len(report_id) > 64:
            raise ValueError("The matched Qualys report has an invalid ID.")
        if not apply:
            return f"{label} has one match, ID {report_id}. Apply to attach it."
    else:
        if state.replacement_requested:
            raise ValueError(
                f"{label} has zero matches. Replacement was already requested. Preview again later."
            )
        minimum_age = timedelta(seconds=report_data.create_reconciliation_timeout())
        eligible_at = state.completed_at + minimum_age
        if not apply:
            return (
                f"{label} has zero matches. Check Qualys for reports created under the "
                f"template name for this target and failure time ({state.completed_at.isoformat()}). "
                f"Replacement requires explicit confirmation and is eligible from {eligible_at.isoformat()}."
            )
        if not replace:
            raise ValueError(
                f"{label} has zero matches. A replacement requires --replace."
            )
        if not force_replace and datetime.now(timezone.utc) < eligible_at:
            raise ValueError(
                f"{label} is too recent for replacement. Eligible from {eligible_at.isoformat()}."
            )
        payload = _replacement_payload(client, state, name, resource_root)
        state = claim_replacement(conn, state, minimum_age)
        response = client.request(
            QualysRequest(
                endpoint="/create/was/report",
                http_method="post",
                payload=payload,
                retry_safe=False,
            )
        )
        report_id = report_data.parse_created_report_id(response)
        LOGGER.info(
            "Qualys returned replacement ID %s for run %s (%s).",
            report_id,
            report_run_id,
            artifact_label,
        )
    attach_report_id(conn, state, report_id)
    return f"{label} reconciled with Qualys ID {report_id}. Resume the original report through its generation workflow."


@qualys_command
def main(argv: Sequence[str] | None = None) -> int:
    """Run the preview-first CLI and return a nonzero status for blocked recovery."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-run-id", required=True, type=int)
    parser.add_argument("--artifact", required=True, choices=("detail", "xml"))
    parser.add_argument(
        "--apply", action="store_true", help="Attach the exact Qualys ID."
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Authorize one replacement if the search is empty.",
    )
    parser.add_argument(
        "--force-replace",
        action="store_true",
        help=(
            "Bypass the Qualys inventory completeness check. Use only when the "
            "search API returns an incomplete inventory and the operator has "
            "visually confirmed in the Qualys UI that no matching report exists. "
            "Requires --replace."
        ),
    )
    arguments = parser.parse_args(argv)
    configure_credential_alert(enabled=arguments.apply)
    if arguments.report_run_id < 1 or (arguments.replace and not arguments.apply):
        parser.error("Use a positive run ID. --replace requires --apply.")
    if arguments.force_replace and not arguments.replace:
        parser.error("--force-replace requires --replace.")
    configure_logging()
    try:
        client = create_qualys_client(load_qualys_credentials_from_environment())
        with closing(connect()) as conn:
            result = reconcile(
                conn,
                client,
                arguments.report_run_id,
                arguments.artifact,
                apply=arguments.apply,
                replace=arguments.replace,
                force_replace=arguments.force_replace,
                resource_root=Path(
                    getenv("WAS_RESOURCE_ROOT") or "/WAS_REPORT_RESOURCES"
                ),
            )
    except (ValueError, report_data.QualysReportCreationUncertainError) as error:
        LOGGER.warning("%s", error)
        print(str(error), file=sys.stderr)
        return 2
    except (
        DatabaseError,
        RequestException,
        XMLSyntaxError,
        LookupError,
        RuntimeError,
        OSError,
    ) as error:
        message = "Reconciliation stopped ({}). Preview again before applying.".format(
            exception_details(error)
        )
        LOGGER.error("%s", message)
        print(message, file=sys.stderr)
        return 1
    LOGGER.info("%s", result)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
