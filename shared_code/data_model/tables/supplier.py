"""Supplier table definitions."""

import typing as t
import uuid

from pydal.validators import IS_EMPTY_OR, IS_IN_SET, IS_URL
from typedal import TypeDAL
from typedal.fields import TypedField
from typedal.helpers import classproperty
from typedal.types import OpRow

from shared_code.data_model.constants import ROLE_SUPPLIER
from shared_code.data_model.constants.catalog import PARTICIPATION_LABELS
from shared_code.data_model.fields import TextArrayField, UUIDReferenceField
from shared_code.data_model.mixins.search import SearchMixin
from shared_code.data_model.representers.lists import comma_separated
from shared_code.data_model.tables.base import BaseTable, EffdtTable
from shared_code.util.olid import generate_supplier_olid

if t.TYPE_CHECKING:
    from shared_code.infra.database import DatabaseContext


def keep_supplier_group_in_sync(cls: type[SupplierEd]) -> t.Callable[[OpRow, int], None]:
    """Keep the supplier RBAC group aligned with the latest active supplier row."""
    db = t.cast("DatabaseContext", cls._db)
    assert db, "Can't use keep_supplier_group_in_sync on a class used without db.define()"
    auth = db.auth
    # access raw rbac because AuthContext doesn't include all these features (update_identity, add_group)
    # (todo)
    rbac = auth.raw_rbac

    def wrapper(_changes: OpRow, row_id: int) -> None:
        row = cls(row_id)
        if not row or row.effstatus is False:
            return

        group_email = f"{row.gid}@supplier"

        if existing := rbac.get_group(row.gid):
            # propagate name changes
            rbac.update_identity(existing["object_id"], email=group_email, name=row.name, fullname=row.name)
        else:
            rbac.add_group(
                group_email,
                row.name,
                [ROLE_SUPPLIER],
                gid=row.gid,
                allow_existing=True,
            )
            db.applog.try_fire(
                {
                    "kind": "event",
                    "action": "supplier-group-created",
                    "user_gid": db.auth.id,
                    "related": row.gid,
                    "details": {
                        "supplier_gid": row.gid,
                        "supplier_name": row.name,
                        "group_email": group_email,
                    },
                },
            )

        rbac.add_permission(row.gid, row.gid, "*")

    return wrapper


class SupplierEd(EffdtTable):
    """Effective-dated supplier source table."""

    name = TypedField(str, label="Naam", required=True)
    olid = TypedField(str, label="OLID", unique=True)
    logo_url = TypedField(str, label="Logo URL")
    catalogue_participation_status = TypedField(
        str,
        label="Catalogusdeelname",
        default="unknown",
        requires=IS_IN_SET(PARTICIPATION_LABELS),
        public=False,
    )
    status_visions = TypedField(
        str,
        label="Status Visies",
        requires=IS_IN_SET(
            {
                "nog niet gedeeld",
                "wil niet delen",
                "in gesprek",
                "compleet",
            },
        ),
    )

    email_domains = TextArrayField(
        label="Email Domeinen",
        comment="Gebruikt voor automatische rol-toekenning",
        represent=comma_separated,
        public=False,
    )

    endpoint_type = TypedField(
        str,
        requires=IS_IN_SET(
            {
                "edu-v": "Eigen Edu-V endpoint",
                "edu-v-kennisnet-v1": "Kennisnet Edu-V v1",
                "edu-v-kennisnet-v2": "Kennisnet Edu-V v2",
                "none": "Geen endpoint",
            }
        ),
        label="Type API endpoint",
        public=False,
    )

    endpoint_base_url = TypedField(
        str | None,
        requires=IS_EMPTY_OR(IS_URL()),
        label="Basis-URL endpoint voor data-import",
        comment="Zonder resource-pad, bijvoorbeeld: https://catalogus.edu-v.kennisnet.nl/v2/",
        public=False,
    )

    endpoint_publisher = TypedField(
        str | None,
        label="Edu-V publisher filter",
        comment="Verplicht voor gedeelde Kennisnet-catalogi; leeg laten voor leverancier-eigen endpoint.",
        public=False,
    )

    endpoint_uses_pagination = TypedField(
        bool,
        label="Edu-V endpoint gebruikt paginering",
        default=False,
        comment="Gebruik start en limit om alle productpagina's op te halen.",
        public=False,
    )

    endpoint_token_url = TypedField(
        str | None,
        # the signed client assertion is sent here, so never over plain HTTP
        requires=IS_EMPTY_OR(
            IS_URL(
                error_message="Vul een geldige HTTPS-URL in; een token-URL via http:// is niet toegestaan",
                allowed_schemes=["https"],
                prepend_scheme="https",
            )
        ),
        label="Edu-V token-URL",
        comment="Alleen invullen als de leverancier een Edu-V token vereist (OAuth private_key_jwt), "
        "bijvoorbeeld: https://leverancier.nl/oauth2/token",
        public=False,
    )

    endpoint_client_id = TypedField(
        str | None,
        label="Edu-V client-ID",
        comment="De client-ID die de leverancier voor ons heeft geregistreerd (niet ons OIN), "
        "bijvoorbeeld: eduv-openkeuzecatalogus. Verplicht als er een token-URL is ingevuld.",
        public=False,
    )

    @classmethod
    def __on_define__(cls, db: TypeDAL) -> None:
        """Generate supplier OLIDs before inserts when none was supplied."""
        super().__on_define__(db)

        def on_insert(fields: SupplierEd) -> None:
            if fields.get("olid"):
                return

            gid = fields.get("gid") or uuid.uuid4()
            fields["gid"] = gid
            fields["olid"] = generate_supplier_olid(gid)

        cls.before_insert(on_insert)
        cls.after_insert(keep_supplier_group_in_sync(cls))

    @classproperty
    def admin_grid(cls) -> str:
        """Return the admin grid identifier for suppliers."""
        return "suppliers"


class Supplier(SupplierEd, SearchMixin, search_fields=("name", "gid", "olid")):
    """Current supplier model view."""


class SupplierParticipation(BaseTable):
    """Columns from the catalogue participation import that Supplier doesn't store.

    One row per supplier. Each import overwrites it, so it keeps no history.
    """

    supplier_gid = UUIDReferenceField(label="Aanbieder", required=True, unique=True)
    official_name = TypedField(str, length=255, label="Officiële naam")
    edu_v_names = TextArrayField(label="Edu-V-namen", represent=comma_separated)
    delivery_route = TypedField(str, length=255, label="Aanleverroute")
    expected_visibility = TypedField(str, length=255, label="Verwacht zichtbaar")
    leading_source = TypedField(str, length=255, label="Leidende bron")
    imported_by = TypedField(str, length=255, label="Geïmporteerd door")
