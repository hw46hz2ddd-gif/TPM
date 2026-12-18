"""Locate exact per-draft reviews without substituting a different revision."""

from django.core.exceptions import ValidationError

from .models import ApplicabilityItem, ApplicabilityReview, AssetPlanVersion


def review_for(version: AssetPlanVersion, number: int | None = None) -> ApplicabilityReview | None:
    reviews = version.applicability_reviews.order_by("-number")
    if number is None:
        return reviews.first()
    if type(number) is int and 0 < number < 2**31:
        review = reviews.filter(number=number).first()
        if review:
            return review
    raise ValidationError("找不到指定复核。", code="review_not_found")


def snapshot(review, rows) -> dict[int, ApplicabilityItem]:
    if review is None:
        return {}
    entries = {item.plan_item_id: item for item in review.items.select_related("origin")}
    if review.item_count != len(rows) or entries.keys() != {row.pk for row in rows}:
        raise ValidationError("复核明细与勾选稿不符。", code="review_inconsistent")
    return entries
