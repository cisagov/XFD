"""Script to run the remote portion of the ASM Sync process."""

# Standard Python Libraries
from datetime import timedelta
import logging
import time

# Third-Party Libraries
import pandas as pd
from pe_asm.remote_step.asm_sync_remote_helpers.enum_subs_from_ips import (
    enum_subs_from_ips,
)
from pe_asm.remote_step.asm_sync_remote_helpers.enum_subs_from_roots import (
    enum_subs_from_roots,
)
from pe_asm.remote_step.asm_sync_remote_helpers.shodan_dedupe import shodan_dedupe
from pe_asm.remote_step.asm_sync_remote_helpers.upsert_cyhy_cidrs import (
    upsert_cyhy_cidrs,
)
from pe_asm.remote_step.asm_sync_remote_query import (
    get_orgs,
    update_cidrs_status,
    update_ips_status,
    update_ips_subs_status,
    update_subs_identified,
    update_subs_status,
)

# Setup logging
LOGGER = logging.getLogger(__name__)


def _format_step_times(times):
    """Format total and per-organization durations for a sync step."""
    org_times = {org: str(timedelta(seconds=seconds)) for org, seconds in times.items()}
    return f"{timedelta(seconds=sum(times.values()))} (H:M:S); by organization: {org_times}"


def run_asm_sync_remote(orgs_list):
    """Run the remote phase of the ASM Sync process."""
    upsert_cidrs_times = {}
    update_cidrs_status_times = {}
    enum_subs_from_roots_times = {}
    enum_subs_from_ips_times = {}
    update_ips_status_times = {}
    update_subs_status_times = {}
    update_ips_subs_status_times = {}
    update_subs_identified_times = {}
    shodan_dedupe_times = {}
    # Only run on the specified orgs
    all_orgs = get_orgs()
    if orgs_list == "all":
        orgs_list_final = [d for d in all_orgs if d.get("report_on")]
    elif orgs_list == "DEMO":
        orgs_list_final = [d for d in all_orgs if d.get("demo")]
    else:
        orgs_list = orgs_list.split(",")
        orgs_list_final = [
            d for d in all_orgs if d.get("cyhy_db_name") in set(orgs_list)
        ]
    orgs_list_final = sorted(orgs_list_final, key=lambda d: d["cyhy_db_name"])
    if len(orgs_list_final) > 1:
        start_org = orgs_list_final[0].get("cyhy_db_name")
        end_org = orgs_list_final[-1].get("cyhy_db_name")
        orgs_logging = f"{start_org} - {end_org}"
    else:
        orgs_logging = orgs_list_final[0].get("cyhy_db_name")

    LOGGER.info(f"--- SQS ASM Sync Process Starting for {orgs_logging} ---")
    sqs_asm_start = time.perf_counter()
    # Retrieve additional info for the specified orgs
    orgs_df = pd.DataFrame(orgs_list_final)
    orgs_df = orgs_df[["organizations_uid", "cyhy_db_name", "name", "agency_type"]]

    # Begin iterating over each org
    for idx, org in orgs_df.iterrows():
        # Run ASM Sync process for this org
        curr_org_name = org.get("cyhy_db_name")
        curr_org_df = org.to_frame().T
        curr_org_uid = list(curr_org_df["organizations_uid"])
        LOGGER.info(
            f"Running ASM Sync process on {curr_org_name}, {idx + 1} of {len(orgs_df)}"
        )
        # Fill the cidrs table with new data from the cyhy_db_assets
        LOGGER.info("Upserting latest CyHy CIDR assets into the CIDRs table...")
        upsert_cidrs_start = time.perf_counter()
        upsert_cyhy_cidrs(curr_org_df)
        upsert_cidrs_time = time.perf_counter() - upsert_cidrs_start
        upsert_cidrs_times[curr_org_name] = upsert_cidrs_time
        LOGGER.info("Finished upserting latest CyHy CIDR assets into the CIDRs table")
        # Update CIDRs "current" status
        LOGGER.info("Updating statuses of this org's CIDRs...")
        update_cidrs_status_start = time.perf_counter()
        update_cidrs_status(curr_org_uid)
        update_cidrs_status_time = time.perf_counter() - update_cidrs_status_start
        update_cidrs_status_times[curr_org_name] = update_cidrs_status_time
        LOGGER.info("Finished updating statuses of this org's CIDRs")
        # Enumerate subdomains from roots
        LOGGER.info("Enumerating sub-domains from root domains...")
        enum_subs_from_roots_start = time.perf_counter()
        enum_subs_from_roots(curr_org_df)
        enum_subs_from_roots_time = time.perf_counter() - enum_subs_from_roots_start
        enum_subs_from_roots_times[curr_org_name] = enum_subs_from_roots_time
        LOGGER.info("Finished enumerating sub-domains from root domains")
        # Enumerate subdomains by performing PTR-based reverse lookup on IPs
        LOGGER.info("Enumerating sub-domains from IPs via reverse lookup...")
        enum_subs_from_ips_start = time.perf_counter()
        enum_subs_from_ips(curr_org_df)
        enum_subs_from_ips_time = time.perf_counter() - enum_subs_from_ips_start
        enum_subs_from_ips_times[curr_org_name] = enum_subs_from_ips_time
        LOGGER.info("Finished enumerating sub-domains from IPs via reverse lookup")
        # Update "current" and "identified" status for IPs, subdomains, and ips_subs records
        LOGGER.info("Updating statuses of this org's IPs...")
        update_ip_status_start = time.perf_counter()
        update_ips_status(curr_org_uid)
        update_ip_status_time = time.perf_counter() - update_ip_status_start
        update_ips_status_times[curr_org_name] = update_ip_status_time
        LOGGER.info("Finished updating statuses of this org's IPs...")
        # Update the current status for subdomains
        LOGGER.info("Updating statuses of this org's subdomains...")
        update_subs_status_start = time.perf_counter()
        update_subs_status(curr_org_uid)
        update_subs_status_time = time.perf_counter() - update_subs_status_start
        update_subs_status_times[curr_org_name] = update_subs_status_time
        LOGGER.info("Finished updating statuses of this org's subdomains")
        # Update the current status for IP-subdomain links
        LOGGER.info("Updating statuses of this org's IP-subdomains links...")
        update_ips_subs_status_start = time.perf_counter()
        update_ips_subs_status(curr_org_uid)
        update_ips_subs_status_time = time.perf_counter() - update_ips_subs_status_start
        update_ips_subs_status_times[curr_org_name] = update_ips_subs_status_time
        LOGGER.info("Finished updating statuses of this org's IP-subdomains links")
        # Update the identified field for subdomains
        LOGGER.info("Updating identified field for this org's subdomains...")
        update_subs_identified_start = time.perf_counter()
        update_subs_identified(curr_org_uid)
        update_subs_identified_time = time.perf_counter() - update_subs_identified_start
        update_subs_identified_times[curr_org_name] = update_subs_identified_time
        LOGGER.info("Finished updating identified field for this org's subdomains")
        # Mark which IPs have Shodan results
        LOGGER.info("Marking IPs with Shodan results...")
        shodan_dedupe_start = time.perf_counter()
        shodan_dedupe(curr_org_df)
        shodan_dedupe_time = time.perf_counter() - shodan_dedupe_start
        shodan_dedupe_times[curr_org_name] = shodan_dedupe_time
        LOGGER.info("Finished marking IPs with Shodan results")
        LOGGER.info(
            f"Finished running ASM Sync on {curr_org_name}, {idx + 1} of {len(orgs_df)}"
        )

    sqs_asm_end = time.perf_counter()
    LOGGER.info(
        f"SQS ASM Sync execution time for {orgs_logging}: {str(timedelta(seconds=(sqs_asm_end - sqs_asm_start)))} (H:M:S)"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Upserting Cidrs: {_format_step_times(upsert_cidrs_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Updating Cidrs Status: {_format_step_times(update_cidrs_status_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Enumerating Subdomains from Roots: {_format_step_times(enum_subs_from_roots_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Enumerating Subdomains from IPs: {_format_step_times(enum_subs_from_ips_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Updating IPs: {_format_step_times(update_ips_status_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Updating Subdomains: {_format_step_times(update_subs_status_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Updating IP-Subdomain Links: {_format_step_times(update_ips_subs_status_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Updating Subdomains Identified Field: {_format_step_times(update_subs_identified_times)}"
    )
    LOGGER.info(
        f"Total ASM Sync execution time for Shodan Dedupe: {_format_step_times(shodan_dedupe_times)}"
    )
    LOGGER.info(f"--- SQS ASM Sync Process Complete for {orgs_logging} ---")
