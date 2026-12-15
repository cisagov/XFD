"""Transform Qualys WAS report XML into legacy-compatible CSV artifacts."""

# Standard Python Libraries
import base64
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
import io
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Union

# Third-Party Libraries
# Parsing is size bounded and uses an entity- and network-disabled parser.
from lxml import objectify  # nosec B410

# First-Party Libraries
from was_reports.reporting.report_xml import RequestBodyReader

VULNERABILITY_HEADER = (
    "VULN_ID,NAME,QID,SEVERITY,BASE CVSS,CWE,CVE,FIRST DETECTION,"
    "LAST DETECTION,GROUP,WEB APPLICATION,URL,PAYLOAD REQUEST,"
    "PAYLOAD RESPONSE,DESCRIPTION,IMPACT,SOLUTION,VULN TYPE"
)
INFORMATION_HEADER = (
    "INFO_ID,NAME,QID,URL,LAST DETECTION,SEVERITY,DESCRIPTION,IMPACT,SOLUTION"
)
QUALYS_DATETIME_FORMAT = "%d %b %Y %I:%M%p %Z"
OPEN_VULNERABILITY_STATUSES = frozenset({"ACTIVE", "NEW", "REOPENED"})
MAX_REPORT_XML_BYTES = 256 * 1024 * 1024


class _TextExtractor(HTMLParser):
    """Collect text content while ignoring HTML markup."""

    def __init__(self) -> None:
        """Initialize extracted text storage."""
        super().__init__()
        self.parts: List[str] = []

    def handle_data(self, data: str) -> None:
        """Collect text found between HTML tags."""
        self.parts.append(data)


@dataclass(frozen=True)
class QidDefinition:
    """Qualys glossary metadata for one QID."""

    severity: str
    title: str
    group: str
    description: str
    impact: str
    solution: str
    cvss: str
    cve: str
    cwe: str


@dataclass(frozen=True)
class VulnerabilityFinding:
    """Qualys vulnerability values used by the legacy CSV artifact."""

    finding_id: str
    qid: str
    url: str
    first_detected: str
    last_detected: str
    potential: bool
    status: str
    payload_request: str
    payload_response: str


@dataclass(frozen=True)
class InformationFinding:
    """Qualys information-gathered values used by the legacy CSV artifact."""

    finding_id: str
    qid: str
    last_detected: str


@dataclass(frozen=True)
class TransformationResult:
    """Generated CSV filenames and graph input values."""

    vulnerability_filename: str
    information_filename: str
    severities: List[str]
    ages: List[int]


def remove_html_tags(value: str) -> str:
    """Return text content with HTML markup removed."""
    extractor = _TextExtractor()
    extractor.feed(value)
    extractor.close()
    return "".join(extractor.parts)


def spreadsheet_safe_field(value: object) -> str:
    """Preserve cell text while neutralizing spreadsheet formula prefixes."""
    field = str(value)
    if field.startswith(("\t", "\r", "\n")) or field.lstrip().startswith(
        ("=", "+", "-", "@")
    ):
        return "'{}".format(field)
    return field


def csv_row(values: Iterable[object]) -> str:
    """Serialize one spreadsheet-safe CSV record without its terminator."""
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow([spreadsheet_safe_field(value) for value in values])
    return output.getvalue()[:-2]


def optional_text(element, child_name: str, default: str = "None") -> str:
    """Return child text or a compatibility default when it is absent."""
    children = element.xpath("./{}".format(child_name))
    if not children:
        return default
    return str(children[0])


def format_payload_request(request) -> str:
    """Format a Qualys payload request as legacy multiline text."""
    method = optional_text(request, "METHOD", "")
    url = optional_text(request, "URL", "")
    header_lines = []
    for header in request.xpath("./HEADERS/HEADER"):
        header_lines.append(
            "{}: {}\n".format(
                optional_text(header, "key", ""),
                optional_text(header, "value", ""),
            )
        )
    body = optional_text(request, "BODY", "")
    return "{} {}\n{}\n{}".format(method, url, "".join(header_lines), body)


def parse_potential(value: str) -> bool:
    """Return whether Qualys marks a finding as potential."""
    return value.strip().lower() in ("1", "true", "yes")


def normalize_finding_status(value: str) -> str:
    """Convert Qualys's report spelling of Re-Opened to the API status."""
    status = value.strip().upper()
    return "REOPENED" if status == "RE-OPENED" else status


def parse_vulnerability_finding(element) -> VulnerabilityFinding:
    """Parse one Qualys vulnerability element."""
    request_elements = element.xpath("./PAYLOADS/PAYLOAD/REQUEST")
    response_elements = element.xpath("./PAYLOADS/PAYLOAD/RESPONSE/CONTENTS")
    payload_request = (
        format_payload_request(request_elements[0]) if request_elements else "n/a"
    )
    payload_response = str(response_elements[0]) if response_elements else "Ti9B"
    return VulnerabilityFinding(
        finding_id=str(element.ID),
        qid=str(element.QID),
        url=str(element.URL),
        first_detected=str(element.FIRST_TIME_DETECTED),
        last_detected=str(element.LAST_TIME_DETECTED),
        potential=parse_potential(str(element.POTENTIAL)),
        status=normalize_finding_status(str(element.STATUS)),
        payload_request=payload_request,
        payload_response=payload_response,
    )


def parse_information_finding(element) -> InformationFinding:
    """Parse one Qualys information-gathered element."""
    return InformationFinding(
        finding_id=str(element.ID),
        qid=str(element.QID),
        last_detected=str(element.LAST_TIME_DETECTED),
    )


def clean_glossary_text(value: object) -> str:
    """Remove HTML markup without discarding textual line breaks."""
    return remove_html_tags(str(value))


def _cvss_base_from_glossary_entry(entry) -> str:
    """Return the CVSS base score from a QID glossary entry.

    Qualys changed its XML structure in late 2026 to nest the CVSS base score
    under CVSS_V3/BASE while leaving the legacy CVSS_BASE field populated with
    the literal string NA. For reports generated before that change, CVSS_BASE
    carries the real value and CVSS_V3/BASE is absent. This function tries the
    new location first and falls back to the legacy field.
    """
    v3_base = optional_text(entry, "CVSS_V3/BASE", "")
    if v3_base and v3_base != "NA":
        return v3_base
    return optional_text(entry, "CVSS_BASE")


def parse_qid_definitions(report) -> Dict[str, QidDefinition]:
    """Return QID glossary definitions keyed by QID string."""
    qid_elements = report.xpath("./GLOSSARY/QID_LIST/QID")
    if not qid_elements:
        raise LookupError("Qualys report does not contain a QID glossary.")

    definitions: Dict[str, QidDefinition] = {}
    for entry in qid_elements:
        qid = str(entry.QID)
        definitions[qid] = QidDefinition(
            severity=str(entry.SEVERITY),
            title=str(entry.TITLE),
            group=optional_text(entry, "GROUP", ""),
            description=clean_glossary_text(entry.DESCRIPTION),
            impact=clean_glossary_text(entry.IMPACT),
            solution=clean_glossary_text(entry.SOLUTION),
            cvss=_cvss_base_from_glossary_entry(entry),
            cve=optional_text(entry, "CVE"),
            cwe=optional_text(entry, "CWE"),
        )
    return definitions


def parse_finding_datetime(value: str) -> datetime:
    """Return a Qualys detection time in UTC, raising ValueError for invalid dates.

    Legacy timestamps use a zone name alone. When Qualys appends a signed
    numeric offset to the name, use that offset to resolve the instant.
    """
    date_text, zone = value.rsplit(" ", 1)
    label, offset = zone[:-5], zone[-5:]
    if label.isascii() and label.isalpha() and offset.startswith(("+", "-")):
        parsed = datetime.strptime(f"{date_text} {offset}", "%d %b %Y %I:%M%p %z")
        return parsed.astimezone(timezone.utc)
    return datetime.strptime(value, QUALYS_DATETIME_FORMAT).replace(tzinfo=timezone.utc)


def finding_age_days(first_detected: str, current_time: datetime) -> int:
    """Return whole UTC days since a Qualys finding was first detected."""
    detected_time = parse_finding_datetime(first_detected)
    resolved_current_time = current_time
    if resolved_current_time.tzinfo is None:
        resolved_current_time = resolved_current_time.replace(tzinfo=timezone.utc)
    return (resolved_current_time.astimezone(timezone.utc) - detected_time).days


def decode_payload_response(encoded_response: str) -> str:
    """Decode a Qualys payload response while preserving commas and lines."""
    return base64.b64decode(encoded_response).decode("utf-8", errors="replace")


def information_csv_row(
    finding: InformationFinding,
    web_application_name: str,
    qid_definition: QidDefinition,
) -> str:
    """Return one legacy-compatible information-gathered CSV row."""
    return csv_row(
        [
            finding.finding_id,
            qid_definition.title,
            finding.qid,
            web_application_name,
            finding.last_detected,
            qid_definition.severity,
            qid_definition.description,
            qid_definition.impact,
            qid_definition.solution,
        ]
    )


def vulnerability_csv_row(
    finding: VulnerabilityFinding,
    web_application_name: str,
    qid_definition: QidDefinition,
) -> str:
    """Return one legacy-compatible vulnerability CSV row."""
    vulnerability_type = "Potential" if finding.potential else "Confirmed"
    return csv_row(
        [
            finding.finding_id,
            qid_definition.title,
            finding.qid,
            qid_definition.severity,
            qid_definition.cvss,
            qid_definition.cwe,
            qid_definition.cve,
            finding.first_detected,
            finding.last_detected,
            qid_definition.group,
            web_application_name,
            finding.url,
            finding.payload_request,
            decode_payload_response(finding.payload_response),
            qid_definition.description,
            qid_definition.impact,
            qid_definition.solution,
            vulnerability_type,
        ]
    )


def parse_report(report_xml: Union[str, bytes, object]):
    """Return a Qualys report XML root from text, bytes, or an XML element."""
    if isinstance(report_xml, str):
        report_bytes = report_xml.encode("utf-8")
    elif isinstance(report_xml, bytes):
        report_bytes = report_xml
    else:
        return report_xml
    if len(report_bytes) > MAX_REPORT_XML_BYTES:
        raise ValueError(
            "Qualys report XML exceeds the {} byte safety limit.".format(
                MAX_REPORT_XML_BYTES
            )
        )
    reader = RequestBodyReader(io.BytesIO(report_bytes), MAX_REPORT_XML_BYTES)
    tree = objectify.parse(
        reader,
        parser=objectify.makeparser(
            resolve_entities=False,
            no_network=True,
            huge_tree=True,
        ),
    )
    if reader.pending and not tree.docinfo.doctype:
        for element in tree.iter("{*}BODY"):
            body = reader.body_text(element)
            if body is not None:
                element._setText(body)
    reader.validate()
    return tree.getroot()


def transform_report_to_csv(
    report_xml: Union[str, bytes, object],
    stakeholder_tag: str,
    asset_directory: Path,
    current_time: Optional[datetime] = None,
) -> TransformationResult:
    """Create legacy WAS CSV artifacts and return chart input lists."""
    report = parse_report(report_xml)
    qid_definitions = parse_qid_definitions(report)
    resolved_current_time = current_time or datetime.now(timezone.utc)
    vulnerability_filename = "vulnerability-list-{}.csv".format(stakeholder_tag)
    information_filename = "information-gathered-list{}.csv".format(stakeholder_tag)
    vulnerability_lines = [VULNERABILITY_HEADER]
    information_lines = [INFORMATION_HEADER]
    severities: List[str] = []
    ages: List[int] = []

    for web_application in report.xpath("./RESULTS/WEB_APPLICATION"):
        web_application_name = str(web_application.NAME)
        for information_element in web_application.xpath(
            "./INFORMATION_GATHERED_LIST/*"
        ):
            information_finding = parse_information_finding(information_element)
            information_lines.append(
                information_csv_row(
                    finding=information_finding,
                    web_application_name=web_application_name,
                    qid_definition=qid_definitions[information_finding.qid],
                )
            )

        for vulnerability_element in web_application.xpath("./VULNERABILITY_LIST/*"):
            vulnerability_finding = parse_vulnerability_finding(vulnerability_element)
            if vulnerability_finding.status == "FIXED":
                continue
            qid_definition = qid_definitions[vulnerability_finding.qid]
            if vulnerability_finding.status in OPEN_VULNERABILITY_STATUSES:
                severities.append(qid_definition.severity)
                ages.append(
                    finding_age_days(
                        vulnerability_finding.first_detected,
                        resolved_current_time,
                    )
                )
            vulnerability_lines.append(
                vulnerability_csv_row(
                    finding=vulnerability_finding,
                    web_application_name=web_application_name,
                    qid_definition=qid_definition,
                )
            )

    asset_directory.mkdir(parents=True, exist_ok=True)
    (asset_directory / vulnerability_filename).write_text(
        "{}\n".format("\n".join(vulnerability_lines)),
        encoding="utf-8",
    )
    (asset_directory / information_filename).write_text(
        "{}\n".format("\n".join(information_lines)),
        encoding="utf-8",
    )
    return TransformationResult(
        vulnerability_filename=vulnerability_filename,
        information_filename=information_filename,
        severities=severities,
        ages=ages,
    )
