"""Private contact query; never registered as an Agent tool or answer payload."""

from app.domain.db.catalog import QueryCatalog, QueryCatalogItem
from app.domain.db.sql_builder import compile_lookup_parameters

DRIVER_CONTACT = "lf_shipment_driver_contact_v1"
DRIVER_CONTACT_SQL = """SELECT DISTINCT TRIM(EXPRESS_NUM) express_num,
    TRIM(DRIVER_NAME) driver_name, TRIM(DRIVER_MOBILE) driver_mobile
    FROM EXPUSER.LF_CESHI WHERE TRIM(EXPRESS_NUM)=:express_num"""


def driver_contact_catalog():
    return QueryCatalog(
        [
            QueryCatalogItem(
                id=DRIVER_CONTACT,
                query_type="unknown",
                description="受控查看运单司机",
                db_slot="express_db",
                sql=DRIVER_CONTACT_SQL,
                roles=("super_admin",),
                required_slots=("express_num",),
                optional_slots=(),
                max_rows=2,
                result_fields=("express_num", "driver_name", "driver_mobile"),
                sensitive_fields=(),
                row_filters={},
                role_fields={},
                enum_labels={},
                presentation_title="",
                field_labels={},
                field_formats={},
            )
        ]
    )


def driver_contact_query(shipment: str):
    result = compile_lookup_parameters(
        driver_contact_catalog().resolve(DRIVER_CONTACT),
        {"express_num": shipment},
        role="super_admin",
    )
    if result is None:
        raise ValueError("DRIVER_CONTACT_PARAMETER_INVALID")
    return result
