"""Calculate legacy WAS summary and chart metrics from Qualys report XML."""

# Standard Python Libraries
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Iterable, Tuple, Union

# Third-Party Libraries
from dateutil.relativedelta import relativedelta

# First-Party Libraries
from was_reports.reporting.report_transformer import (
    OPEN_VULNERABILITY_STATUSES,
    normalize_finding_status,
    parse_finding_datetime,
    parse_report,
)

GROUP_LABELS = {
    "PATH": "Path Disclosure",
    "INFO": "Information Disclosure",
    "XSS": "Cross-Site Scripting",
    "BURP": "Burp",
    "SQL": "SQL Injection",
    "BUGCROWD": "Bugcrowd",
}
OWASP_LABELS = {
    "A1": "Broken Access Control",
    "A2": "Security Misconfiguration",
    "A3": "Software Supply Chain Failures",
    "A4": "Cryptographic Failures",
    "A5": "Injection",
    "A6": "Insecure Design",
    "A7": "Authentication Failures",
    "A8": "Software or Data Integrity Failures",
    "A9": "Security Logging and Alerting Failures",
    "A10": "Mishandling of Exceptional Conditions",
}


@dataclass(frozen=True)
class SummaryMetrics:
    """Qualys global summary values consumed by the report template."""

    start_date: str
    security_risk: str
    total_information_findings: str
    web_application_count: str
    sensitive_content_count: str
    risk_color: str
    sensitive_color: str


@dataclass(frozen=True)
class FindingMetrics:
    """Finding counts and trends consumed by WAS charts and template fields."""

    group_counts: Dict[str, int]
    owasp_counts: Dict[str, int]
    fixed_monthly: Dict[str, int]
    vulnerabilities_monthly: Dict[str, int]
    fixed_count: int
    total_count: int
    new_count: int
    reopened_count: int
    active_count: int


def risk_color(security_risk: str) -> str:
    """Return a six-digit report card color, using gray for unrated risks."""
    colors = {
        "High": "CB0000",
        "Medium": "FFC702",
        "Low": "32CB00",
    }
    return colors.get(security_risk, "595959")


def status_color(value: Union[str, int]) -> str:
    """Return green for zero and red for a nonzero report value."""
    return "5e9732" if str(value) == "0" else "c41230"


@dataclass
class SensitiveContentCounts:
    """Track status coverage and fixed findings without retaining sensitive data."""

    classified: int = 0
    fixed: int = 0
    missing_status: bool = False

    def record(self, finding) -> None:
        """Classify one result using its direct STATUS, flagging unusable values."""
        statuses = finding.findall("{*}STATUS")
        if (
            len(statuses) != 1
            or next(statuses[0].iterchildren(), None) is not None
            or not (statuses[0].text or "").strip()
        ):
            self.missing_status = True
            return
        self.classified += 1
        if normalize_finding_status(statuses[0].text) == "FIXED":
            self.fixed += 1

    def excluding_fixed(self, reported_total: str) -> str:
        """Return the nonfixed count, or N/A when the XML lacks complete detail."""
        if self.missing_status or reported_total.strip() != str(self.classified):
            return "N/A"
        return str(self.classified - self.fixed)


def calculate_summary_metrics(report_xml) -> SummaryMetrics:
    """Return global summary values from a Qualys WAS report."""
    report = parse_report(report_xml)
    generation_datetime = str(report.HEADER.GENERATION_DATETIME)
    security_risk = str(report.SUMMARY.GLOBAL_SUMMARY.SECURITY_RISK)
    sensitive_counts = SensitiveContentCounts()
    for finding in report.xpath(
        "./RESULTS/SENSITIVE_CONTENT_LIST/SENSITIVE_CONTENT | "
        "./RESULTS/WEB_APPLICATION/SENSITIVE_CONTENT_LIST/SENSITIVE_CONTENT"
    ):
        sensitive_counts.record(finding)
    sensitive_content_count = sensitive_counts.excluding_fixed(
        str(report.SUMMARY.GLOBAL_SUMMARY.SENSITIVE_CONTENT)
    )
    return SummaryMetrics(
        start_date=generation_datetime[:11],
        security_risk=security_risk,
        total_information_findings=str(
            report.SUMMARY.GLOBAL_SUMMARY.INFORMATION_GATHERED
        ),
        web_application_count=str(report.SUMMARY.GLOBAL_SUMMARY.WEB_APPLICATIONS),
        sensitive_content_count=sensitive_content_count,
        risk_color=risk_color(security_risk),
        sensitive_color=status_color(sensitive_content_count),
    )


def increment_severity_count(counts: list[int], severity: str) -> None:
    """Count one open finding, rejecting severity values outside levels 1–5."""
    if severity not in ("1", "2", "3", "4", "5"):
        raise ValueError("Open Qualys finding has an invalid severity level.")
    counts[int(severity) - 1] += 1


def missing_application_names(
    result_names: Iterable[str], appendix_names: Iterable[str]
) -> Iterable[str]:
    """Yield appendix names without a result container, matching names by occurrence."""
    remaining = Counter(result_names)
    for name in appendix_names:
        if remaining[name]:
            remaining[name] -= 1
        else:
            yield name


def grouped_severity_rows(report_xml) -> list[tuple[str, list[int]]]:
    """Count open findings per grouped application using the QID glossary."""
    report = parse_report(report_xml)
    if report.xpath("./RESULTS/VULNERABILITY_LIST/VULNERABILITY"):
        raise ValueError("Flat Qualys findings require verified application ownership.")
    definitions = {
        str(entry.QID): entry for entry in report.xpath("./GLOSSARY/QID_LIST/QID")
    }
    rows = []
    for application in report.xpath("./RESULTS/WEB_APPLICATION"):
        counts = [0, 0, 0, 0, 0]
        for finding in application.xpath("./VULNERABILITY_LIST/VULNERABILITY"):
            if (
                normalize_finding_status(str(finding.STATUS))
                in OPEN_VULNERABILITY_STATUSES
            ):
                increment_severity_count(
                    counts, str(definitions[str(finding.QID)].SEVERITY)
                )
        rows.append((str(application.NAME), counts))
    missing_names = missing_application_names(
        (name for name, counts in rows),
        (str(name) for name in report.xpath("./APPENDIX/WEB_APPLICATION/NAME")),
    )
    rows.extend((name, [0] * 5) for name in missing_names)
    return rows


def severity_totals_from_rows(
    rows: Iterable[list[int]],
) -> Tuple[str, str, str, str, str]:
    """Sum the five columns of Attachment 2 for the section 4.2 table."""
    totals = [0, 0, 0, 0, 0]
    for counts in rows:
        for index, count in enumerate(counts):
            totals[index] += count
    return (
        str(totals[0]),
        str(totals[1]),
        str(totals[2]),
        str(totals[3]),
        str(totals[4]),
    )


def calculate_severity_totals(report_xml) -> Tuple[str, str, str, str, str]:
    """Return severity totals for open findings in grouped report XML."""
    return severity_totals_from_rows(
        counts for name, counts in grouped_severity_rows(report_xml)
    )


def initialize_monthly_counts(current_time: datetime) -> Dict[str, int]:
    """Create the legacy 12-month dictionary from newest to oldest month."""
    monthly_counts: Dict[str, int] = {}
    for month_offset in range(12):
        key_date = current_time - relativedelta(months=month_offset)
        monthly_counts[key_date.strftime("%B %Y")] = 0
    return monthly_counts


def increment_monthly_counts(
    monthly_counts: Dict[str, int],
    finding_datetime: str,
    current_time: datetime,
) -> None:
    """Apply the legacy cumulative month comparison to one finding date."""
    parsed_datetime = parse_finding_datetime(finding_datetime)
    resolved_current_time = current_time
    if resolved_current_time.tzinfo is None:
        resolved_current_time = resolved_current_time.replace(tzinfo=timezone.utc)
    for month_offset in range(12):
        key_date = resolved_current_time - relativedelta(months=month_offset)
        if parsed_datetime <= key_date:
            monthly_counts[key_date.strftime("%B %Y")] += 1


def qid_classifications(report) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Return QID-to-group and QID-to-OWASP mappings."""
    groups: Dict[str, str] = {}
    owasp_categories: Dict[str, str] = {}
    for qid_element in report.xpath("./GLOSSARY/QID_LIST/QID"):
        qid = str(qid_element.QID)
        group_elements = qid_element.xpath("./GROUP")
        owasp_elements = qid_element.xpath("./OWASP")
        groups[qid] = str(group_elements[0]) if group_elements else ""
        owasp_categories[qid] = str(owasp_elements[0]) if owasp_elements else "None"
    return groups, owasp_categories


def count_classifications(
    qid_counts: Counter, qid_groups: Dict[str, str], qid_owasp: Dict[str, str]
) -> Tuple[Dict[str, int], Dict[str, int]]:
    """Count nonfixed findings using legacy codes or Qualys display values.

    Qualified OWASP codes must refer to 2025, the edition used by the chart.
    Unknown and absent classifications leave their respective counts unchanged.
    """
    group_counts = {label: 0 for label in GROUP_LABELS.values()}
    owasp_counts = {label: 0 for label in OWASP_LABELS.values()}
    owasp_codes = {
        "A" + code[1:].zfill(2): label for code, label in OWASP_LABELS.items()
    }
    owasp_codes.update(OWASP_LABELS)
    for qid, count in qid_counts.items():
        group = qid_groups.get(qid, "").strip()
        group_label = GROUP_LABELS.get(group, group)
        if group_label in group_counts:
            group_counts[group_label] += count
        code, separator, description = qid_owasp.get(qid, "").strip().partition(":")
        if separator and description.strip().partition(" ")[0] != "2025":
            continue
        owasp_label = owasp_codes.get(code)
        if owasp_label:
            owasp_counts[owasp_label] += count
    return group_counts, owasp_counts


def calculate_finding_metrics(
    report_xml,
    current_time: datetime,
) -> FindingMetrics:
    """Calculate status, category, and monthly finding metrics."""
    report = parse_report(report_xml)
    fixed_monthly = initialize_monthly_counts(current_time)
    vulnerabilities_monthly = initialize_monthly_counts(current_time)
    qid_counts: Counter = Counter()
    fixed_count = 0
    new_count = 0
    reopened_count = 0
    active_count = 0
    nonfixed_count = 0

    for vulnerability in report.xpath(
        "./RESULTS/WEB_APPLICATION/VULNERABILITY_LIST/VULNERABILITY"
    ):
        status = normalize_finding_status(str(vulnerability.STATUS))
        if status == "FIXED":
            fixed_count += 1
            increment_monthly_counts(
                fixed_monthly,
                str(vulnerability.LAST_TIME_DETECTED),
                current_time,
            )
            continue

        nonfixed_count += 1
        if status == "NEW":
            new_count += 1
        if status == "REOPENED":
            reopened_count += 1
        if status == "ACTIVE":
            active_count += 1
        increment_monthly_counts(
            vulnerabilities_monthly,
            str(vulnerability.FIRST_TIME_DETECTED),
            current_time,
        )
        qid_counts[str(vulnerability.QID)] += 1

    qid_groups, qid_owasp = qid_classifications(report)
    group_counts, owasp_counts = count_classifications(
        qid_counts, qid_groups, qid_owasp
    )

    return FindingMetrics(
        group_counts=group_counts,
        owasp_counts=owasp_counts,
        fixed_monthly=fixed_monthly,
        vulnerabilities_monthly=vulnerabilities_monthly,
        fixed_count=fixed_count,
        total_count=nonfixed_count + fixed_count,
        new_count=new_count,
        reopened_count=reopened_count,
        active_count=active_count,
    )


def fixed_percentage(fixed_count: int, total_count: int) -> int:
    """Return the truncated fixed percentage used by the legacy donut chart."""
    if total_count == 0:
        return 0
    return int(fixed_count / total_count * 100)
