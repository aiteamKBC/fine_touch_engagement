"""Local copies of the sales-channel databases (B040 / T028; design:
Engineering/schema/central-crm-master-model.md §3.3).

One PostgreSQL schema per channel (`src_kent_wnl`, `src_kent_fine_touch`). The models are
generated from `apps.channel_mirror.spec`, which is also the synchronisation column allow-list.
Only the synchronisation worker writes these tables (not yet implemented: live synchronisation
and the initial load need separate owner authorisation). Application code reads them through
the `unified` views, never directly.
"""

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from apps.channel_mirror import spec as s

_FIELD_FACTORIES = {
    s.BIGINT: lambda: models.BigIntegerField(null=True, blank=True),
    s.INT: lambda: models.IntegerField(null=True, blank=True),
    s.SMALLINT: lambda: models.SmallIntegerField(null=True, blank=True),
    s.TEXT: lambda: models.TextField(null=True, blank=True),  # noqa: DJ001 (mirror of source)
    s.BOOL: lambda: models.BooleanField(null=True, blank=True),
    s.TS: lambda: models.DateTimeField(null=True, blank=True),
    s.JSON: lambda: models.JSONField(null=True, blank=True),
    s.UUID: lambda: models.UUIDField(null=True, blank=True),
    s.STRKEY: lambda: models.CharField(max_length=200, null=True, blank=True),  # noqa: DJ001
    s.MONEY: lambda: models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True),
    s.DIM: lambda: models.DecimalField(max_digits=8, decimal_places=1, null=True, blank=True),
}

_PK_FACTORIES = {
    s.BIGINT: lambda: models.BigIntegerField(primary_key=True),
    s.UUID: lambda: models.UUIDField(primary_key=True),
    s.STRKEY: lambda: models.CharField(max_length=200, primary_key=True),
}


def _model_name(channel: s.Channel, table: s.Table) -> str:
    return channel.model_prefix + "".join(part.title() for part in table.name.split("_"))


def _short(channel: s.Channel) -> str:
    return {"kent_wnl": "kwnl", "kent_fine_touch": "kft"}[channel.code]


def _build(channel: s.Channel, table: s.Table) -> type[models.Model]:
    attrs: dict = {"__module__": __name__, "id": _PK_FACTORIES[table.pk]()}
    for column in table.columns:
        field = _FIELD_FACTORIES[column.kind]()
        if column.ref:
            field.db_index = True
        attrs[column.name] = field
    attrs.update(
        sync_row_hash=models.CharField(max_length=64),
        sync_source_xid=models.BigIntegerField(null=True, blank=True),
        sync_first_seen_at=models.DateTimeField(db_default=Now()),
        sync_updated_at=models.DateTimeField(db_default=Now()),
        sync_deleted_at=models.DateTimeField(null=True, blank=True),
    )
    prefix = f"{_short(channel)}_{table.name}"
    attrs["Meta"] = type(
        "Meta",
        (),
        {
            "db_table": f'{channel.schema}"."{table.name}',
            "default_permissions": (),
            "ordering": ("id",),
            "constraints": [
                models.CheckConstraint(
                    condition=Q(sync_row_hash__regex=r"^[0-9a-f]{64}$"),
                    name=f"{prefix}_hash_format",
                ),
            ],
        },
    )
    attrs["__doc__"] = (
        f"Mirror of {channel.code} `{table.source}` (schema {channel.schema}). "
        f"Not mirrored: {', '.join(table.excluded) or 'nothing'}."
    )
    return type(_model_name(channel, table), (models.Model,), attrs)


MIRROR_MODELS: dict[tuple[str, str], type[models.Model]] = {}
for _channel in s.CHANNELS:
    for _table in _channel.tables:
        _model = _build(_channel, _table)
        globals()[_model.__name__] = _model
        MIRROR_MODELS[(_channel.code, _table.name)] = _model
