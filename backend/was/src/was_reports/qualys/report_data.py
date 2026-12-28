"""Qualys report data functions for WAS reporting."""

# Standard Python Libraries
from dataclasses import dataclass
import logging
from pathlib import Path
import time
from typing import Callable, Dict, Optional

# Third-Party Libraries
from defusedxml import ElementTree as DefusedElementTree

# Qualys XML parsing below always supplies entity- and network-disabled parsers.
from lxml import etree, objectify  # nosec B410

# E only constructs escaped outbound XML and never parses input.
from lxml.builder import E  # nosec B410
import requests

# First-Party Libraries
from was_reports.qualys.qualys_client import (
    QualysClient,
    QualysInvalidCredentialsError,
    QualysRequest,
)
from was_reports.utils.env import getenv
from was_reports.utils.operation_cancellation import (
    cancellable_sleep,
    raise_if_operation_cancelled,
)

WEBAPP_REPORT_TEMPLATE_ID = "1994875"
DETAIL_REPORT_TEMPLATE_ID = "2201149"
CUSTOMER_PARENT_TAG = "WAS_CUSTOMERS"
DEFAULT_CREATE_RECONCILE_TIMEOUT_SECONDS = 1800.0
DEFAULT_CREATE_RECONCILE_POLL_SECONDS = 30.0
FINDING_LOOKUP_BATCH_SIZE = 500
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class QualysReportReference:
    """Identifying fields returned by the Qualys report search API."""

    report_id: str
    name: str
    report_format: str
    status: str | None


@dataclass(frozen=True)
class QualysFindingDetails:
    """Verified application identity and optional status metadata for a finding."""

    application: tuple[str, str]
    status: str | None
    last_detected: str | None
    is_ignored: str | None


@dataclass(frozen=True)
class QualysTagDetails:
    """Identifying fields returned by an exact Qualys tag lookup."""

    tag_id: str
    name: str
    description: str


class QualysReportCreationUncertainError(RuntimeError):
    """Indicate that Qualys may have created a report that was not found."""


def _positive_float_setting(name: str, default: float) -> float:
    """Return a positive floating-point environment setting."""
    raw_value = getenv(name, str(default))
    try:
        value = float(raw_value) if raw_value is not None else default
    except ValueError as error:
        raise ValueError("{} must be numeric.".format(name)) from error
    if value <= 0:
        raise ValueError("{} must be greater than zero.".format(name))
    return value


def create_reconciliation_timeout() -> float:
    """Return the search window shared by generation and operator reconciliation."""
    return _positive_float_setting(
        "WAS_QUALYS_CREATE_RECONCILE_TIMEOUT_SECONDS",
        DEFAULT_CREATE_RECONCILE_TIMEOUT_SECONDS,
    )


def xml_to_string(root) -> str:
    """Serialize an XML object for submission to Qualys."""
    objectify.deannotate(root, xsi_nil=True, pytype=True, xsi=True)
    etree.cleanup_namespaces(root)
    return etree.tostring(root, encoding="unicode")


def _ownership_field(element, name: str) -> str:
    """Read one nonempty scalar field or reject an ambiguous ownership response."""
    fields = element.findall(name)
    if len(fields) != 1 or len(fields[0]) or not (fields[0].text or "").strip():
        raise LookupError("Qualys returned an incomplete or ambiguous ownership field.")
    return fields[0].text


def _optional_finding_field(element, name: str) -> str | None:
    """Read optional scalar metadata only when Qualys supplies it unambiguously."""
    fields = element.findall(name)
    if len(fields) != 1 or len(fields[0]):
        return None
    return (fields[0].text or "").strip() or None


def _parse_finding_applications(
    response: str, finding_type: str, requested: dict[str, str]
) -> dict[tuple[str, str], QualysFindingDetails]:
    """Verify every ID and QID in the batch before exposing finding metadata."""
    root = DefusedElementTree.fromstring(response.encode(), forbid_dtd=True)
    if (
        root.tag != "ServiceResponse"
        or _ownership_field(root, "responseCode") != "SUCCESS"
        or _ownership_field(root, "hasMoreRecords").strip().lower() != "false"
    ):
        raise LookupError("Qualys finding ownership lookup failed or was truncated.")
    if root.find("count") is not None:
        count = _ownership_field(root, "count").strip()
        if count != str(len(requested)):
            raise LookupError(
                "Qualys finding ownership count does not match the request."
            )
    data = root.findall("data")
    if len(data) != 1:
        raise LookupError("Qualys returned incomplete or ambiguous finding records.")

    applications = {}
    for record in data[0]:
        if record.tag != "Finding":
            raise LookupError("Qualys returned an unexpected finding record.")
        finding_id = _ownership_field(record, "id")
        identity = (finding_type, finding_id)
        if (
            identity in applications
            or _ownership_field(record, "type") != finding_type
            or _ownership_field(record, "qid") != requested.get(finding_id)
        ):
            raise LookupError("Qualys returned conflicting finding ownership data.")
        web_apps = record.findall("webApp")
        if len(web_apps) != 1:
            raise LookupError("Qualys did not return exactly one finding owner.")
        applications[identity] = QualysFindingDetails(
            application=(
                _ownership_field(web_apps[0], "name"),
                _ownership_field(web_apps[0], "url"),
            ),
            status=_optional_finding_field(record, "status"),
            last_detected=_optional_finding_field(record, "lastDetectedDate"),
            is_ignored=_optional_finding_field(record, "isIgnored"),
        )
    if len(applications) != len(requested):
        raise LookupError("Qualys did not identify every flat report finding.")
    return applications


def resolve_finding_applications(
    client: QualysClient, findings: dict[tuple[str, str], str]
) -> dict[tuple[str, str], tuple[str, str]]:
    """Resolve typed finding identities to their verified application names and URLs."""
    return {
        identity: details.application
        for identity, details in resolve_finding_details(client, findings).items()
    }


def resolve_finding_details(
    client: QualysClient, findings: dict[tuple[str, str], str]
) -> dict[tuple[str, str], QualysFindingDetails]:
    """Resolve exact application ownership and status metadata by type, ID, and QID.

    Search each type separately because numeric IDs can belong to multiple types.
    A failed or incomplete batch raises an error before any mapping is returned.
    """
    ids_by_type: dict[str, list[str]] = {}
    for finding_type, finding_id in findings:
        if (
            finding_type not in ("VULNERABILITY", "INFORMATION_GATHERED")
            or not finding_id.isascii()
            or not finding_id.isdecimal()
        ):
            raise LookupError("Invalid Qualys finding type or ID for ownership lookup.")
        ids_by_type.setdefault(finding_type, []).append(finding_id)

    applications = {}
    for finding_type, finding_ids in ids_by_type.items():
        for start in range(0, len(finding_ids), FINDING_LOOKUP_BATCH_SIZE):
            batch = finding_ids[start : start + FINDING_LOOKUP_BATCH_SIZE]
            requested = {
                finding_id: findings[(finding_type, finding_id)] for finding_id in batch
            }
            payload = E.ServiceRequest(
                E.preferences(E.limitResults(str(len(batch) + 1)), E.verbose("false")),
                E.filters(
                    E.Criteria(", ".join(batch), field="id", operator="IN"),
                    E.Criteria(finding_type, field="type", operator="EQUALS"),
                ),
            )
            response = client.request(
                QualysRequest(
                    endpoint="/search/was/finding",
                    payload=xml_to_string(payload),
                    http_method="POST",
                )
            )
            applications.update(
                _parse_finding_applications(response, finding_type, requested)
            )
    return applications


def build_tag_lookup_payload(tag_name: str) -> str:
    """Build the Qualys tag lookup request payload."""
    root = E.ServiceRequest(
        E.filters(
            E.Criteria(str(tag_name), field="name", operator="EQUALS"),
        )
    )
    return xml_to_string(root)


def parse_tag_details(
    response_xml: str, requested_name: str, *, verify_identity: bool = False
) -> QualysTagDetails:
    """Parse identifying fields from an exact Qualys tag lookup response."""
    root = objectify.fromstring(
        response_xml.encode(),
        parser=objectify.makeparser(resolve_entities=False, no_network=True),
    )
    if verify_identity and (
        root.getroottree().docinfo.doctype
        or root.tag != "ServiceResponse"
        or root.xpath("./responseCode/text()") != ["SUCCESS"]
        or root.xpath("./count/text()") != ["1"]
        or root.xpath("./hasMoreRecords/text()") not in ([], ["false"])
        or root.xpath("./isDone/text()") not in ([], ["true"])
    ):
        raise LookupError("Qualys did not confirm a unique target tag.")
    if int(root.count) == 0:
        raise LookupError("No Qualys tag found with the supplied name.")
    if int(root.count) != 1 or len(root.xpath("./data/Tag")) != 1:
        raise LookupError(
            "Qualys tag lookup is ambiguous; an exact unique tag is required."
        )
    tag = root.data.Tag
    if verify_identity and (
        tag.xpath("./name/text()") != [requested_name]
        or len(tag.xpath("./id/text()")) != 1
        or not str(tag.id).isascii()
        or not str(tag.id).isdecimal()
    ):
        raise LookupError("Qualys did not confirm the original report target.")
    tag_name = str(tag.name) if tag.xpath("./name") else requested_name
    description = str(tag.description) if tag.xpath("./description") else tag_name
    return QualysTagDetails(
        tag_id=str(tag.id),
        name=tag_name,
        description=description,
    )


def parse_tag_id(response_xml: str) -> str:
    """Parse a Qualys tag ID while preserving the established helper API."""
    return parse_tag_details(response_xml, "").tag_id


def get_tag_details(
    client: QualysClient, tag_name: str, *, verify_identity: bool = False
) -> QualysTagDetails:
    """Return the ID and display fields for one exact Qualys tag lookup."""
    response_xml = client.request(
        QualysRequest(
            endpoint="search/am/tag",
            payload=build_tag_lookup_payload(tag_name),
        )
    )
    return parse_tag_details(response_xml, tag_name, verify_identity=verify_identity)


def get_tag_id(client: QualysClient, tag_name: str) -> str:
    """Return the Qualys tag ID for a stakeholder tag name."""
    return get_tag_details(client, tag_name).tag_id


def build_webapp_count_payload(tag_name: str) -> str:
    """Build the Qualys web application count payload."""
    root = E.ServiceRequest(
        E.filters(
            E.Criteria(str(tag_name), field="tags.name", operator="EQUALS"),
        )
    )
    return xml_to_string(root)


def parse_count(response_xml: str) -> int:
    """Parse a Qualys count response."""
    root = objectify.fromstring(
        response_xml.encode(),
        parser=objectify.makeparser(resolve_entities=False, no_network=True),
    )
    return int(root.count)


def count_webapps(client: QualysClient, tag_name: str) -> int:
    """Return the number of web applications associated with a tag."""
    response_xml = client.request(
        QualysRequest(
            endpoint="/count/was/webapp",
            payload=build_webapp_count_payload(tag_name),
            http_method="POST",
        )
    )
    return parse_count(response_xml)


def build_customer_tags_payload(
    parent_tag_name: str = CUSTOMER_PARENT_TAG,
) -> str:
    """Build the Qualys request for child stakeholder tags."""
    root = E.ServiceRequest(
        E.preferences(E.limitResults("1000")),
        E.filters(
            E.Criteria(
                str(parent_tag_name),
                field="name",
                operator="EQUALS",
            ),
        ),
    )
    return xml_to_string(root)


def parse_customer_tags(response_xml: str) -> Dict[str, str]:
    """Return stakeholder tag names mapped to their descriptions."""
    root = objectify.fromstring(
        response_xml.encode(),
        parser=objectify.makeparser(resolve_entities=False, no_network=True),
    )
    parent_tags = root.xpath("./data/Tag")
    if not parent_tags:
        raise LookupError("Qualys did not return the WAS customer parent tag.")

    customer_tags: Dict[str, str] = {}
    for tag in parent_tags[0].xpath("./children/list/Tag"):
        tag_name = str(tag.name)
        description_elements = tag.xpath("./description")
        description = str(description_elements[0]) if description_elements else tag_name
        customer_tags[tag_name] = description
    return customer_tags


def list_customer_tags(
    client: QualysClient,
    parent_tag_name: str = CUSTOMER_PARENT_TAG,
) -> Dict[str, str]:
    """Return Qualys child tags under the WAS customer parent tag."""
    response_xml = client.request(
        QualysRequest(
            endpoint="/search/am/tag",
            payload=build_customer_tags_payload(parent_tag_name),
            http_method="POST",
        )
    )
    return parse_customer_tags(response_xml)


def load_report_template(template_path: Path):
    """Load a Qualys report request XML template."""
    if not template_path.is_file():
        raise FileNotFoundError(
            "Qualys report template not found at {}.".format(str(template_path))
        )
    return objectify.fromstring(
        template_path.read_bytes(),
        parser=objectify.makeparser(resolve_entities=False, no_network=True),
    )


def build_webapp_report_payload(
    report_name: str,
    tag_id: str,
    template_path: Path,
    template_id: str = WEBAPP_REPORT_TEMPLATE_ID,
) -> str:
    """Build a Qualys XML web application report request payload."""
    root = load_report_template(template_path)
    root.data.Report.template.id = template_id
    root.data.Report.config.webAppReport.target.tags.included.tagList.Tag.id = tag_id
    name_element = etree.Element("name")
    name_element.text = etree.CDATA(report_name)
    root.data.Report.replace(root.data.Report.name, name_element)
    root.data.Report.format = "XML"
    return xml_to_string(root)


def build_detail_report_payload(
    report_name: str,
    target_id: str,
    template_path: Path,
    from_webapp_id: bool = False,
    template_id: str = DETAIL_REPORT_TEMPLATE_ID,
) -> str:
    """Build a Qualys PDF detail report request payload."""
    root = load_report_template(template_path)
    root.data.Report.template.id = template_id
    if from_webapp_id:
        root.data.Report.config.webAppReport.target.webapps.WebApp.id = target_id
    else:
        root.data.Report.config.webAppReport.target.tags.included.tagList.Tag.id = (
            target_id
        )
    name_element = etree.Element("name")
    name_element.text = etree.CDATA(report_name)
    root.data.Report.replace(root.data.Report.name, name_element)
    root.data.Report.format = "PDF"
    return xml_to_string(root)


def parse_created_report_id(response_xml: str) -> str:
    """Parse a created Qualys report ID from a create-report response."""
    root = objectify.fromstring(
        response_xml.encode(),
        parser=objectify.makeparser(resolve_entities=False, no_network=True),
    )
    response_code = root.findtext("responseCode")
    if response_code != "SUCCESS":
        raise RuntimeError(
            "Qualys report creation failed with response code {}.".format(response_code)
        )
    identifiers = root.xpath("./data/Report/id/text()")
    if (
        root.tag != "ServiceResponse"
        or root.xpath("./responseCode/text()") != ["SUCCESS"]
        or len(root.xpath("./data/Report")) != 1
        or len(identifiers) != 1
        or not identifiers[0].isascii()
        or not identifiers[0].isdecimal()
    ):
        raise QualysReportCreationUncertainError(
            "Qualys create did not return a single numeric report ID."
        )
    return str(identifiers[0])


def build_report_search_payload(report_name: str, report_format: str) -> str:
    """Build an exact Qualys report search for timeout reconciliation."""
    root = E.ServiceRequest(
        E.filters(
            E.Criteria(report_name, field="name", operator="EQUALS"),
            E.Criteria(report_format, field="format", operator="EQUALS"),
        ),
    )
    return xml_to_string(root)


def _validate_recovery_search(root, reports) -> None:
    """Require a complete inventory before it can authorize a replacement."""
    counts = root.xpath("./count/text()")
    data = root.xpath("./data")
    more = root.xpath("./hasMoreRecords")
    done = root.xpath("./isDone")
    if (
        root.getroottree().docinfo.doctype
        or root.xpath("./responseCode/text()") != ["SUCCESS"]
        or not (more or done)
        or (more and [field.text for field in more] != ["false"])
        or (done and [field.text for field in done] != ["true"])
        or len(data) > 1
        or root.xpath("./data/*[not(self::Report or self::list)]")
        or root.xpath("./data/list/*[not(self::Report)]")
        or root.xpath(
            "./data/text()[normalize-space()] | ./data/list/text()[normalize-space()]"
        )
        or (root.find("count") is not None and counts != [str(len(reports))])
        or (not data and counts != ["0"])
    ):
        raise QualysReportCreationUncertainError(
            "Qualys search did not establish a complete report inventory."
        )


def parse_report_search(
    response_xml: str, *, require_complete: bool = False
) -> list[QualysReportReference]:
    """Parse report references returned by the Qualys report search API."""
    root = objectify.fromstring(
        response_xml.encode(),
        parser=objectify.makeparser(resolve_entities=False, no_network=True),
    )
    if root.tag != "ServiceResponse" or str(root.findtext("responseCode")) != "SUCCESS":
        raise QualysReportCreationUncertainError(
            "Qualys report search was not successful."
        )
    if (root.findtext("hasMoreRecords") or "false").strip().lower() != "false":
        raise QualysReportCreationUncertainError("Qualys report search was truncated.")
    references: list[QualysReportReference] = []
    reports = root.xpath("./data/Report | ./data/list/Report")
    if require_complete:
        _validate_recovery_search(root, reports)
    for report in reports:
        report_ids = report.xpath("./id")
        names = report.xpath("./name")
        formats = report.xpath("./format")
        statuses = report.xpath("./status")
        if require_complete and any(
            len(fields) != 1
            or fields[0].getchildren()
            or not (fields[0].text or "").strip()
            for fields in (report_ids, names, formats)
        ):
            raise QualysReportCreationUncertainError(
                "Qualys search returned ambiguous report identity."
            )
        if not report_ids or not names or not formats:
            raise QualysReportCreationUncertainError(
                "Qualys report search returned an incomplete record."
            )
        if not str(report_ids[0]).strip():
            raise QualysReportCreationUncertainError(
                "Qualys report search returned an empty report ID."
            )
        references.append(
            QualysReportReference(
                report_id=str(report_ids[0]),
                name=str(names[0]),
                report_format=str(formats[0]),
                status=str(statuses[0]) if statuses else None,
            )
        )
    return references


def search_reports(
    client: QualysClient,
    report_name: str,
    report_format: str,
    *,
    require_complete: bool = False,
) -> list[QualysReportReference]:
    """Search for an exact report name and format in the caller's scope."""
    response_xml = client.request(
        QualysRequest(
            endpoint="/search/was/report",
            payload=build_report_search_payload(report_name, report_format),
            http_method="POST",
        )
    )
    reports = parse_report_search(response_xml, require_complete=require_complete)
    matches = [
        report
        for report in reports
        if report.name == report_name and report.report_format == report_format
    ]
    if require_complete and len(matches) != len(reports):
        raise QualysReportCreationUncertainError(
            "Qualys returned records outside the requested name and format."
        )
    return matches


def reconcile_created_report(
    client: QualysClient,
    report_name: str,
    report_format: str,
    operation_label: str,
    timeout_seconds: float | None = None,
    poll_seconds: float | None = None,
    sleep_function: Callable[[float], None] = time.sleep,
    monotonic_function: Callable[[], float] = time.monotonic,
) -> str:
    """Find one report created despite an uncertain create response."""
    resolved_timeout = timeout_seconds or create_reconciliation_timeout()
    resolved_poll = poll_seconds or _positive_float_setting(
        "WAS_QUALYS_CREATE_RECONCILE_POLL_SECONDS",
        DEFAULT_CREATE_RECONCILE_POLL_SECONDS,
    )
    deadline = monotonic_function() + resolved_timeout
    while True:
        raise_if_operation_cancelled()
        try:
            matching_reports = search_reports(client, report_name, report_format)
        except QualysInvalidCredentialsError as error:
            raise QualysInvalidCredentialsError(creation_uncertain=True) from error
        if len(matching_reports) == 1:
            report_id = matching_reports[0].report_id
            LOGGER.info(
                "Recovered Qualys %s ID %s after an uncertain create response.",
                operation_label,
                report_id,
            )
            return report_id
        if len(matching_reports) > 1:
            raise QualysReportCreationUncertainError(
                "Multiple Qualys {} records matched unique report name {}; "
                "manual reconciliation is required.".format(
                    operation_label,
                    report_name,
                )
            )
        if monotonic_function() >= deadline:
            raise QualysReportCreationUncertainError(
                "Qualys {} creation timed out and no matching report appeared "
                "within {} seconds.".format(
                    operation_label,
                    int(resolved_timeout),
                )
            )
        LOGGER.info(
            "Waiting for Qualys %s %s to become searchable after a create timeout.",
            operation_label,
            report_name,
        )
        cancellable_sleep(resolved_poll, sleep_function=sleep_function)


def create_report_with_recovery(
    client: QualysClient,
    payload: str,
    report_name: str,
    report_format: str,
    operation_label: str,
    report_request_key: str | None = None,
    creation_intent_claim: Callable[[], bool] | None = None,
) -> str:
    """Reconcile stable requests before atomically claiming their first create.

    The caller must persist intent per request key and artifact before returning
    True from creation_intent_claim. Existing intent returns False and never
    permits replacement, even when Qualys search is still eventually consistent.
    The marker must survive failures and must not be cleared merely on timeout.
    report_name must remain identical for the same request key and artifact.
    """
    if creation_intent_claim is not None and report_request_key is None:
        raise ValueError("A creation intent claim requires a stable request key.")
    if report_request_key is not None:
        if not report_request_key.strip() or not report_name.strip():
            raise ValueError("Stable request key and report name must not be empty.")
        matches = search_reports(client, report_name, report_format)
        if len(matches) > 1:
            raise QualysReportCreationUncertainError(
                "Multiple reports matched the stable request; manual reconciliation is required."
            )
        if matches:
            return matches[0].report_id
        if creation_intent_claim is None:
            raise QualysReportCreationUncertainError(
                "Stable request has no report and no persistent creation-intent claim; creation is held."
            )
        fresh_intent = creation_intent_claim()
        if fresh_intent is False:
            return reconcile_created_report(
                client=client,
                report_name=report_name,
                report_format=report_format,
                operation_label=operation_label,
            )
        if fresh_intent is not True:
            raise QualysReportCreationUncertainError(
                "Creation intent claim did not explicitly authorize creation."
            )
    try:
        response_xml = client.request(
            QualysRequest(
                endpoint="/create/was/report",
                payload=payload,
                http_method="post",
            )
        )
    except (requests.ConnectionError, requests.Timeout) as error:
        LOGGER.warning(
            "Qualys %s creation response was uncertain (%s); searching for "
            "the unique report name before any replacement is attempted.",
            operation_label,
            type(error).__name__,
        )
        try:
            return reconcile_created_report(
                client=client,
                report_name=report_name,
                report_format=report_format,
                operation_label=operation_label,
            )
        except QualysReportCreationUncertainError as reconciliation_error:
            raise reconciliation_error from error
    return parse_created_report_id(response_xml)


def create_webapp_xml_report(
    client: QualysClient,
    report_name: str,
    tag_id: str,
    template_path: Path,
    template_id: str = WEBAPP_REPORT_TEMPLATE_ID,
    report_request_key: str | None = None,
    creation_intent_claim: Callable[[], bool] | None = None,
) -> str:
    """Create a Qualys XML web application report and return its report ID."""
    return create_report_with_recovery(
        client=client,
        payload=build_webapp_report_payload(
            report_name=report_name,
            tag_id=tag_id,
            template_path=template_path,
            template_id=template_id,
        ),
        report_name=report_name,
        report_format="XML",
        operation_label="XML report",
        report_request_key=report_request_key,
        creation_intent_claim=creation_intent_claim,
    )


def create_detail_pdf_report(
    client: QualysClient,
    report_name: str,
    target_id: str,
    template_path: Path,
    from_webapp_id: bool = False,
    template_id: str = DETAIL_REPORT_TEMPLATE_ID,
    report_request_key: str | None = None,
    creation_intent_claim: Callable[[], bool] | None = None,
) -> str:
    """Create a Qualys PDF detail report and return its report ID."""
    return create_report_with_recovery(
        client=client,
        payload=build_detail_report_payload(
            report_name=report_name,
            target_id=target_id,
            template_path=template_path,
            from_webapp_id=from_webapp_id,
            template_id=template_id,
        ),
        report_name=report_name,
        report_format="PDF",
        operation_label="detail PDF report",
        report_request_key=report_request_key,
        creation_intent_claim=creation_intent_claim,
    )


def get_report_xml(client: QualysClient, report_id: str) -> str:
    """Download a generated Qualys WAS report as XML."""
    return client.request(
        QualysRequest(
            endpoint="/download/was/report/{}".format(report_id),
            http_method="get",
        )
    )


def parse_report_status(response_xml: str) -> Optional[str]:
    """Parse a Qualys report status response."""
    # This parser disables external entities and network access.
    root = etree.fromstring(  # nosec B320
        response_xml.encode(),
        parser=etree.XMLParser(resolve_entities=False, no_network=True),
    )
    response_code = root.findtext("./responseCode")
    if response_code is not None and response_code != "SUCCESS":
        raise RuntimeError("Qualys report status request was rejected.")
    status = root.find("./data/Report/status")
    if status is None:
        raise ValueError("Qualys report status response is missing status.")
    if not status.text or not status.text.strip():
        raise ValueError("Qualys report status response has an empty status.")
    return status.text


def get_report_status(client: QualysClient, report_id: str) -> Optional[str]:
    """Return the status for a generated Qualys report."""
    response_xml = client.request(
        QualysRequest(
            endpoint="/status/was/report/{}".format(report_id),
            http_method="get",
        )
    )
    return parse_report_status(response_xml)


def delete_report(client: QualysClient, report_id: str) -> bool:
    """Delete a temporary Qualys report and return whether it succeeded."""
    response_xml = client.request(
        QualysRequest(endpoint="/delete/was/report/{}".format(report_id))
    )
    root = objectify.fromstring(
        response_xml.encode(),
        parser=objectify.makeparser(resolve_entities=False, no_network=True),
    )
    return str(root.responseCode) == "SUCCESS"
