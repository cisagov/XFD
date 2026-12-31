"""Retrieve maximum WAS finding ages across all severity levels from Qualys."""

# Standard Python Libraries
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

# Third-Party Libraries
from dateutil.parser import isoparse
from defusedxml import ElementTree as DefusedElementTree
from defusedxml.common import DefusedXmlException

# lxml is used only to construct trusted outbound Qualys request XML.
from lxml import etree, objectify  # nosec B410

# The builder creates elements from application-controlled names.
from lxml.builder import E  # nosec B410

# First-Party Libraries
from was_reports.qualys.qualys_client import QualysClient, QualysRequest

FINDING_SEARCH_ENDPOINT = "search/was/finding"
ACTIVE_FINDING_STATUSES = "ACTIVE, NEW, REOPENED"
MINIMAL_SEVERITY = "1"
MEDIUM_SEVERITY = "2"
SERIOUS_SEVERITY = "3"
CRITICAL_SEVERITY = "4"
URGENT_SEVERITY = "5"


@dataclass(frozen=True)
class FindingAges:
    """Maximum age values displayed on the report card."""

    minimal_days: int
    medium_days: int
    serious_days: int
    critical_days: int
    urgent_days: int


def build_oldest_finding_payload(stakeholder_tag: str, severity: str) -> str:
    """Build the preserved one-result Qualys finding search payload."""
    root = E.ServiceRequest(
        E.filters(
            E.Criteria(
                stakeholder_tag,
                field="webApp.tags.name",
                operator="EQUALS",
            ),
            E.Criteria(
                ACTIVE_FINDING_STATUSES,
                field="status",
                operator="IN",
            ),
            E.Criteria(severity, field="severity", operator="EQUALS"),
            E.Criteria(
                "FALSE_POSITIVE",
                field="ignoredReason",
                operator="NOT EQUALS",
            ),
        ),
        E.preferences(E.limitResults("1")),
    )
    objectify.deannotate(root, xsi_nil=True, pytype=True, xsi=True)
    return etree.tostring(root).decode()


def parse_first_detected(response_xml: str) -> Optional[datetime]:
    """Return the first finding's detection timestamp when one exists."""
    try:
        root = DefusedElementTree.fromstring(response_xml, forbid_dtd=True)
    except (DefusedElementTree.ParseError, DefusedXmlException) as error:
        raise ValueError("Qualys returned unsafe or invalid finding XML.") from error
    date_element = root.find("./data/Finding/firstDetectedDate")
    if date_element is None or date_element.text is None:
        return None
    detected_at = isoparse(date_element.text)
    if detected_at.tzinfo is None:
        return detected_at.replace(tzinfo=timezone.utc)
    return detected_at.astimezone(timezone.utc)


def finding_age_days(
    first_detected: Optional[datetime],
    current_time: datetime,
) -> int:
    """Return whole elapsed UTC days or zero when no finding exists."""
    if first_detected is None:
        return 0
    resolved_current_time = current_time
    if resolved_current_time.tzinfo is None:
        resolved_current_time = resolved_current_time.replace(tzinfo=timezone.utc)
    return (resolved_current_time.astimezone(timezone.utc) - first_detected).days


def retrieve_finding_ages(
    client: QualysClient,
    stakeholder_tag: str,
    current_time: Optional[datetime] = None,
) -> FindingAges:
    """Retrieve maximum finding ages for all severity levels (1-5)."""
    resolved_current_time = current_time or datetime.now(timezone.utc)
    minimal_response = client.request(
        QualysRequest(
            endpoint=FINDING_SEARCH_ENDPOINT,
            payload=build_oldest_finding_payload(
                stakeholder_tag,
                MINIMAL_SEVERITY,
            ),
        )
    )
    medium_response = client.request(
        QualysRequest(
            endpoint=FINDING_SEARCH_ENDPOINT,
            payload=build_oldest_finding_payload(
                stakeholder_tag,
                MEDIUM_SEVERITY,
            ),
        )
    )
    serious_response = client.request(
        QualysRequest(
            endpoint=FINDING_SEARCH_ENDPOINT,
            payload=build_oldest_finding_payload(
                stakeholder_tag,
                SERIOUS_SEVERITY,
            ),
        )
    )
    critical_response = client.request(
        QualysRequest(
            endpoint=FINDING_SEARCH_ENDPOINT,
            payload=build_oldest_finding_payload(
                stakeholder_tag,
                CRITICAL_SEVERITY,
            ),
        )
    )
    urgent_response = client.request(
        QualysRequest(
            endpoint=FINDING_SEARCH_ENDPOINT,
            payload=build_oldest_finding_payload(
                stakeholder_tag,
                URGENT_SEVERITY,
            ),
        )
    )
    return FindingAges(
        minimal_days=finding_age_days(
            parse_first_detected(minimal_response),
            resolved_current_time,
        ),
        medium_days=finding_age_days(
            parse_first_detected(medium_response),
            resolved_current_time,
        ),
        serious_days=finding_age_days(
            parse_first_detected(serious_response),
            resolved_current_time,
        ),
        critical_days=finding_age_days(
            parse_first_detected(critical_response),
            resolved_current_time,
        ),
        urgent_days=finding_age_days(
            parse_first_detected(urgent_response),
            resolved_current_time,
        ),
    )
