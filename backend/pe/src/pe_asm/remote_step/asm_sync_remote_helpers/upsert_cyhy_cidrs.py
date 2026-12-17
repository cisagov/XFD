"""Upsert CyHy database CIDR data (cyhy_db_assets) into the cidrs table."""

# Standard Python Libraries
import datetime
import logging

# Third-Party Libraries
from pe_asm.remote_step.asm_sync_remote_query import connect, query_cyhy_assets
import psycopg2.extras as extras

# Setup logging
LOGGER = logging.getLogger(__name__)


def upsert_cyhy_cidrs(orgs_df):
    """
    Upsert CIDR data from cyhy_db_assets into the cidrs table.

    For each organization in orgs_df, queries the currently-active CyHy
    assets from cyhy_db_assets and inserts or updates the corresponding
    rows in the cidrs table using a direct SQL batch upsert.

    The cyhy_db_assets.network column is typed as inet in PostgreSQL while
    cidrs.network is typed as cidr.  The SQL template converts each value
    with NETWORK(%s::inet), which casts the string to inet and then
    extracts the network address as cidr, ensuring the types are compatible
    without relying on the insert_cidr stored procedure (which contains
    cross-type inet << cidr comparisons that PostgreSQL cannot resolve).

    Args:
        orgs_df: DataFrame containing at minimum 'organizations_uid' and
                 'cyhy_db_name' columns for each organization to process.

    Raises:
        ConnectionError: When the PE database connection cannot be established.
        ValueError: When the 'cyhy_db' data source is not found in the
                    data_source table.
    """
    conn = connect()
    if conn is None:
        raise ConnectionError("Unable to connect to the PE database")

    today = datetime.datetime.today().date()

    # Look up the data_source_uid for 'cyhy_db' once before iterating.
    try:
        with conn.cursor() as source_cursor:
            source_cursor.execute(
                "SELECT data_source_uid FROM data_source WHERE name = %s",
                ("cyhy_db",),
            )
            source_row = source_cursor.fetchone()
        if source_row is None:
            raise ValueError("Data source 'cyhy_db' not found in data_source table")
        data_source_uid = source_row[0]
    except Exception:
        conn.close()
        raise

    for _org_index, org_row in orgs_df.iterrows():
        org_uid = org_row["organizations_uid"]
        org_name = org_row["cyhy_db_name"]

        networks = query_cyhy_assets(org_name)
        if networks is None:
            conn.close()
            raise RuntimeError(
                "query_cyhy_assets returned None for org %s; "
                "the CyHy API query may have failed due to a connection error or timeout"
                % org_name
            )
        if networks.empty:
            LOGGER.info("No CyHy assets found for org %s", org_name)
            continue

        cidr_records = [
            (net_row["network"], str(org_uid), str(data_source_uid), today, today)
            for _net_index, net_row in networks.iterrows()
            if net_row["network"] is not None
        ]

        if not cidr_records:
            LOGGER.info("No non-null networks found for org %s", org_name)
            continue

        try:
            with conn.cursor() as insert_cursor:
                extras.execute_values(
                    insert_cursor,
                    """
                    INSERT INTO cidrs
                        (network, organizations_uid, data_source_uid, first_seen, last_seen)
                    VALUES %s
                    ON CONFLICT (organizations_uid, network)
                    DO UPDATE SET last_seen = EXCLUDED.last_seen
                    """,
                    cidr_records,
                    template="(NETWORK(%s::inet), %s::uuid, %s::uuid, %s, %s)",
                )
            conn.commit()
            LOGGER.info("Upserted %d CIDRs for org %s", len(cidr_records), org_name)
        except Exception:
            conn.rollback()
            LOGGER.exception("Failed to upsert CIDRs for org %s", org_name)

    conn.close()
