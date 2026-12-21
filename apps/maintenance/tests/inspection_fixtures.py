from dataclasses import replace

from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.tests.test_asset_plan_triggers import TriggerFixture


class InspectionFixture(TriggerFixture):
    def add_other(self):
        pk = self.catalog_a.items.get(task_id="O-1").pk
        source = replace(self.draft.items[1], catalog_item_id=pk)
        self.extra = self.publish(replace(self.draft, items=(source,)), pk)
        self.save(self.both, self.extra, expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        self.m, self.o, self.other_o = self.version.items.order_by("position").values_list("pk", flat=True)

    def inspect_save(self, *changes, number=0, review=1, **kwargs):
        from apps.maintenance.asset_plan_inspections import save_inspections

        options = dict(draft_number=self.version.number, expected_review_number=review, expected_number=number,
                       changes=changes, actor=self.peer, change_reason=" 核对 ")
        return save_inspections(self.asset.pk, **(options | kwargs))
