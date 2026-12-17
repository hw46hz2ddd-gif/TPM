"""Append an engineering finding for a specific pending review."""

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .catalog_history import ReviewScope, require_current, review_scope
from .catalog_identity import IdentityCase, make_case
from .catalog_reviews import _conflict, _locked_version, _write_decision
from .catalog_versions import _check_actor, _required_text
from .models import CatalogAdjudication, CatalogDecision, CatalogReview

Pairs = tuple[tuple[int, int], ...]
Outcome = CatalogAdjudication.Outcome


def _invalid() -> ValidationError:
    return ValidationError("请核对事项、对应的新旧来源行和裁定结论。", code="invalid_finding")


def _validate_pairs(pairs: Pairs) -> None:
    if not isinstance(pairs, tuple) or any(
        not isinstance(pair, tuple) or len(pair) != 2 or any(type(pk) is not int or pk <= 0 for pk in pair)
        for pair in pairs
    ) or len(set(pairs)) != len(pairs):
        raise _invalid()


def _manual_case(review_id: int, scope: ReviewScope, outcome: str, pairs: Pairs) -> IdentityCase:
    if len(pairs) != 1 or outcome not in (Outcome.REUSED, Outcome.RENUMBERED):
        raise _invalid()
    old_id, new_id = pairs[0]
    old = {row.id: key for key, row in scope.last_seen.items()}.get(old_id)
    new = {row.id: key for key, row in scope.current.items()}.get(new_id)
    if old is None or new is None or (old == new) != (outcome == Outcome.REUSED):
        raise _invalid()
    before, after = scope.last_seen[old], scope.current[new]
    if any(before in case.before and after in case.after for case in scope.cases):
        raise _invalid()
    return make_case(review_id, "manual", (), (before,), (after,))


def _listed_case(scope: ReviewScope, case_key: str, outcome: str, pairs: Pairs) -> IdentityCase:
    case = next((c for c in scope.cases if c.key == case_key), None)
    if case is None:
        raise _invalid()
    if case.kind == "same_id":
        if outcome not in (Outcome.SAME_TASK, Outcome.REUSED) or pairs:
            raise _invalid()
    elif outcome == Outcome.RENUMBERED:
        before, after = {r.id for r in case.before}, {r.id for r in case.after}
        if not pairs or any(a not in before or b not in after for a, b in pairs):
            raise _invalid()
    elif outcome != Outcome.INDEPENDENT or pairs:
        raise _invalid()
    return case


@transaction.atomic
def record_adjudication(
    review_id: int, *, case_key: str | None, outcome: str, actor: AbstractBaseUser,
    reason: str, reference: str, pairs: Pairs = (),
) -> CatalogAdjudication:
    _check_actor(actor)
    reference = _required_text(reference)
    reason = _required_text(reason)
    if type(review_id) is not int or not 0 < review_id < 2**63:
        raise _conflict()
    _validate_pairs(pairs)
    version_id = CatalogReview.objects.filter(pk=review_id).values_list("version_id", flat=True).first()
    if version_id is None:
        raise _conflict()
    version = _locked_version(version_id)
    review = version.reviews.order_by("-round_no").first()
    if review is None or review.pk != review_id or review.status != CatalogReview.Status.PENDING:
        raise _conflict()
    require_current(review)
    if review.decisions.exists():
        raise ValidationError("已记录工程决定，不可追加裁定。", code="stage_conflict")

    scope = review_scope(review)
    if case_key is None:
        case = _manual_case(review_id, scope, outcome, pairs)
    else:
        case = _listed_case(scope, case_key, outcome, pairs)
    if review.adjudications.filter(case_key=case.key).exists():
        raise ValidationError("该事项已有裁定。", code="duplicate_finding")

    row = CatalogAdjudication(
        review=review, kind=case.kind, case_key=case.key, sources=case.sources,
        outcome=outcome, pairs=[list(pair) for pair in pairs],
        actor=actor, reason=reason, reference=reference,
    )
    CatalogAdjudication._writer.bulk_create([row])
    if outcome in (Outcome.REUSED, Outcome.RENUMBERED):
        _write_decision(review, CatalogDecision.Stage.ENGINEERING, False, actor, reference, reason)
    return row
