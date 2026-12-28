"""PE API query helpers used by pe_mailer."""

# Standard Python Libraries
import json
import logging

# Third-Party Libraries
from pe_reports.data.config import staging_config
import requests

LOGGER = logging.getLogger(__name__)

API_DIC = staging_config(section="pe_api")
pe_api_key = API_DIC.get("pe_api_key")
pe_api_url = API_DIC.get("pe_api_url")


def get_org_contacts(cyhy_db_name):
    """Retrieve an organization's DISTRO and TECHNICAL contacts from the PE API.

    Args:
        cyhy_db_name: The organization's CyHy database name.

    Returns:
        dict: Contact email addresses grouped by contact type:
            ``{"DISTRO": [str, ...], "TECHNICAL": [str, ...]}``.
    """
    endpoint_url = pe_api_url + "org_contacts_by_cyhy_db_name"
    headers = {
        "Content-Type": "application/json",
        "access_token": pe_api_key,
    }
    contact_dict = {"DISTRO": [], "TECHNICAL": []}

    try:
        response = requests.post(
            endpoint_url,
            headers=headers,
            json={"cyhy_db_name": cyhy_db_name},
            timeout=60,
        )
        response.raise_for_status()

        for contact in response.json():
            email = contact.get("email")
            contact_type = contact.get("contact_type")

            if email and contact_type in contact_dict:
                contact_dict[contact_type].append(email)

    except requests.exceptions.RequestException as err:
        LOGGER.error(
            "Unable to retrieve PE API contacts for %s: %s",
            cyhy_db_name,
            err,
        )
    except json.decoder.JSONDecodeError as err:
        LOGGER.error(
            "Invalid PE API contact response for %s: %s",
            cyhy_db_name,
            err,
        )

    return contact_dict
