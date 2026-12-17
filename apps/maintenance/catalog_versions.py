"""Register the complete result of one static catalog preflight, or return the original."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from .checklist_catalog import task_key
from .models import CatalogItem, CatalogVersion
from .template_validation import CatalogSource, ValidationFailure, read_catalog


def _check_actor(actor: AbstractBaseUser) -> None:
    if not isinstance(actor, get_user_model()) or actor._state.adding or actor.pk is None:
        raise ValidationError("请提供已保存的操作人账号。", code="invalid_actor")


def _required_text(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("必须提供非空文本。", code="required")
    return value.strip()


def _rows(source: CatalogSource):
    for row in source.items:
        yield {
            "task_key": task_key(row.task_id),
            "task_id": row.task_id,
            "description_cn": row.description_cn,
            "responsible": row.responsible.value,
            "cadence": row.cadence.value,
            "sheet_name": row.sheet_name,
            "source_row_number": row.source_row_number,
        }


def _insert_items(version: CatalogVersion, source: CatalogSource) -> None:
    CatalogItem._writer.bulk_create([CatalogItem(version=version, **row) for row in _rows(source)])


def _verify_items(version: CatalogVersion, source: CatalogSource) -> None:
    stored = {row.task_key: row for row in version.items.all()}
    if len(stored) == len(source.items):
        for expected in _rows(source):
            item = stored.get(expected["task_key"])
            if item is None or any(getattr(item, name) != value for name, value in expected.items()):
                break
        else:
            return
    raise ValidationError("已存条目与目录内容不一致。", code="catalog_conflict")


def register_catalog(
    data: bytes, *, filename: str, source_ref: str, actor: AbstractBaseUser
) -> CatalogVersion | ValidationFailure:
    source = read_catalog(data, filename=filename)
    if isinstance(source, ValidationFailure):
        return source
    _check_actor(actor)
    source_ref = _required_text(source_ref)
    key = {"sha256": source.identity.sha256, "parser_version": source.identity.parser_version}
    with transaction.atomic():
        version = CatalogVersion.objects.filter(**key).first()
        if version is None:
            # There is no row to lock on first registration. Only recover a race on this exact key.
            try:
                with transaction.atomic():
                    version = CatalogVersion(**key, source_ref=source_ref, created_by=actor)
                    CatalogVersion._writer.bulk_create([version])
            except IntegrityError:
                version = CatalogVersion.objects.filter(**key).first()
                if version is None:
                    raise
            else:
                _insert_items(version, source)
                return version
        _verify_items(version, source)
        return version
