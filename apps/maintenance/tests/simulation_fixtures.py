from dataclasses import replace
from io import BytesIO

from django.core.exceptions import ValidationError
from openpyxl import load_workbook

from apps.maintenance import asset_plan_simulation as service
from apps.maintenance.asset_maintenance_exemption import save_exemption
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange as C, save_triggers
from apps.maintenance.catalog_versions import register_catalog
from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_catalog_comparison import workbook_bytes
from apps.maintenance.tests.test_trigger_rules import TIME


SHIFT = dict(TIME, rule="shift", shift="A", shift_basis="交接前")


class SimulationFixture(InspectionFixture):
    def maintain(self, *changes, number=0, review=1, **kwargs):
        options = dict(draft_number=self.version.number, expected_review_number=review, expected_number=number,
                       actor=self.peer, change_reason="首批依据", changes=changes or (C(self.m, "save", TIME),))
        return save_triggers(self.asset.pk, **(options | kwargs))

    def ready(self):
        self.add_other()
        self.review(Judgment(self.m, "applicable", "手册"), Judgment(self.o, "excluded", "无此部件"),
                    Judgment(self.other_o, "applicable", "班前"), draft_number=2)
        self.maintain()
        self.inspect_save(C(self.other_o, "save", SHIFT))

    def exempt(self, **kwargs):
        options = dict(draft_number=self.version.number, expected_review_number=1, expected_number=0,
                       actor=self.actor, action="record", reason="仅点检", reference="X1", change_reason="核对")
        return save_exemption(self.asset.pk, **(options | kwargs))

    def replace_template(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.resolve(2)

    def error_code(self, fn, *args, **kwargs):
        with self.assertRaises(ValidationError) as caught:
            fn(*args, **kwargs)
        return caught.exception.code

    def seed_round(self, state="pending", number=1):
        from apps.maintenance.models import PlanReviewCounter, PlanReviewDecision, PlanReviewRound
        from apps.maintenance.simulation_snapshot import capture_candidate, pack

        payload, digest = pack(capture_candidate(self.asset.pk).snapshot)
        common = dict(asset_uuid=self.asset.pk, number=number)
        row, = PlanReviewRound._writer.bulk_create([PlanReviewRound(
            **common, version=self.version, draft_number=self.version.number, plan=self.version.plan,
            submitted_by=self.actor, payload=payload, digest=digest, state=state)])
        if state != "pending":
            PlanReviewDecision._writer.bulk_create([PlanReviewDecision(
                **common, round=row, actor=self.peer, note="请修订", action=state)])
        if number == 1:
            PlanReviewCounter._writer.bulk_create([PlanReviewCounter(**common, plan=self.version.plan)])
        else:
            PlanReviewCounter._writer.filter(plan=self.version.plan).update(number=number)
        return row


class P100Fixture(SimulationFixture):
    def catalog(self, *rows):
        monthly = [("M01", "润滑", "Maintenance")]
        data = workbook_bytes([(k, v, "Operator") for k, v in rows], monthly=monthly)
        book = load_workbook(BytesIO(data))
        book["Checklist - Other"].append(("O01", "观察", "Operator"))
        stream = BytesIO()
        book.save(stream)
        return register_catalog(stream.getvalue(), filename="synthetic.xlsx", source_ref="test", actor=self.actor)

    def checked_p100(self):
        pk = self.asset.pk
        self.asset.asset_code = "P-100"
        self.asset.save()
        self.save(self.choice, expected_number=1)
        ids = [self.catalog_a.items.get(task_id=key).pk for key in ("M01", "O01")]
        sources = tuple(replace(i, catalog_item_id=n) for i, n in zip(self.draft.items, ids, strict=True))
        self.save(self.publish(replace(self.draft, items=sources), *ids), expected_number=2)
        self.version = AssetPlanVersion.objects.get(number=3)
        self.m, self.o = self.version.items.order_by("position").values_list("pk", flat=True)
        for n in range(5):
            self.applicable(self.m, self.o, expected=n)
        for n in range(2):
            self.maintain(C(self.m, "save", dict(TIME, basis=f"维护{n}")), number=n, review=5)
        for n in range(4):
            self.inspect_save(C(self.o, "save", dict(SHIFT, basis=f"点检{n}")), number=n, review=5)
        p = service.prepare_plan_review(pk)
        submitted = service.submit_plan_review(pk, actor=self.actor, expected=p.expected)
        returned = service.decide_plan_review(pk, key=submitted.key, action="returned", actor=self.peer,
                                              note="请订正 O01 的班次依据")
        self.inspect_save(C(self.o, "save", dict(SHIFT, basis="点检3", shift_basis="班末")),
                          number=4, review=5, expected_round=1)
        next_round = service.submit_plan_review(pk, actor=self.actor, expected=service.prepare_plan_review(pk).expected)
        done = service.decide_plan_review(pk, key=next_round.key, action="checked", actor=self.peer)
        return p, submitted, returned, done
