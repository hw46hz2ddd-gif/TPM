from contextlib import ExitStack
from dataclasses import replace
from unittest.mock import patch

from django.test import TestCase

from .. import calendar_input, calendar_report, document_input, joint_sources, roster_input, signal_input
from ..asset_plan_triggers import TriggerChange
from ..calendar_coverage import Span as DateSpan
from ..joint_input import prepare_candidates
from ..roster_time import Span as ShiftSpan
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import CALENDAR, JointPlanFixture
from .roster_fixtures import at


BUILDERS = {
    "calendar": (calendar_input, "prepare", "build_calendar_report"),
    "roster": (roster_input, "prepare_roster", "build_roster_report"),
    "documents": (document_input, "prepare_documents", "build_document_report"),
    "signals": (signal_input, "prepare_signals", "build_signal_report"),
}


class JointSourcesTests(JointPlanFixture, TestCase):
    def reports(self, asset_id, **supplied):
        with ExitStack() as stack:
            def spy(module, name):
                return stack.enter_context(patch.object(module, name, wraps=getattr(module, name)))

            read_gaps = spy(joint_sources, "read_plan_activation_gaps")
            read_pair = spy(joint_sources, "consistent_document_source")
            summarize = spy(calendar_report, "summarize")
            calls = {kind: (spy(module, prepare), spy(joint_sources, build))
                     for kind, (module, prepare, build) in BUILDERS.items()}
            inputs = prepare_candidates(**supplied)
            src = joint_sources.read_sources(asset_id, inputs)
            with self.assertNumQueries(0):
                sections = joint_sources.build_sections(inputs, src)

        has_documents = supplied.get("documents") is not None
        counts = read_gaps.call_count, read_pair.call_count
        self.assertEqual(counts, (0, 1) if has_documents else (1, 0))
        self.assertEqual(src.ledger is not None, has_documents)
        self.assertEqual(summarize.call_count, int(supplied.get("calendar") is not None))
        for kind, (prepare, build) in calls.items():
            present = supplied.get(kind) is not None
            self.assertEqual((prepare.call_count, build.call_count), (int(present),) * 2, kind)
            self.assertEqual(getattr(sections, kind) is not None, present, kind)
            if present:
                self.assertIs(build.call_args.args[1], src.gaps)
        if sections.roster is not None:
            coverage = sections.calendar.coverage if sections.calendar is not None else None
            self.assertIs(calls["roster"][1].call_args.args[2], coverage)
        if has_documents:
            self.assertIs(sections.documents.ledger, src.ledger)
        return src, sections

    def test_empty_is_provided(self):
        self.device_a()
        src, absent = self.reports(self.asset.pk)
        self.assertEqual(src.gaps.current.counts, (0, 12, 5))
        self.assertEqual((absent.calendar, absent.roster, absent.documents, absent.signals), (None,) * 4)

        empty = {kind: replace(value, rows=()) for kind, value in candidates().items()}
        _, sections = self.reports(self.asset.pk, **empty)
        self.assertEqual(sections.calendar.coverage.missing, (DateSpan(jan(9), jan(12), 4),))
        self.assertEqual(sections.roster.coverage.gaps, (ShiftSpan(at(10, 0), at(12, 0)),))
        self.assertEqual(sections.documents.catalog.pages, ())
        self.assertEqual(sections.signals.items[0].rank, 10)

        other = candidates()["signals"]
        other.rows[0].asset_code = "B"
        _, unrelated = self.reports(self.asset.pk, signals=other)
        self.assertEqual(unrelated.signals.items[0].rank, 10)

    def test_bad_headers_keep_diagnostics(self):
        self.device_a()
        supplied = candidates()
        _, controls = self.reports(self.asset.pk, **supplied)
        for kind, value in supplied.items():
            for rows in ((), (None,)):
                with self.subTest(kind=kind, rows=rows):
                    invalid = replace(value, ref="", rows=rows)
                    _, sections = self.reports(self.asset.pk, **{**supplied, kind: invalid})
                    data = {
                        "calendar": sections.calendar.coverage.data,
                        "roster": sections.roster.coverage.timed.data,
                        "documents": sections.documents.catalog.data,
                        "signals": sections.signals.catalog.prepared,
                    }[kind]
                    self.assertFalse(data.header.valid)
                    self.assertEqual(len(data.rows), len(rows))
                    if rows:
                        self.assertTrue(data.rows[0].issues)
                    for other in supplied.keys() - {kind}:
                        if kind == "calendar" and other == "roster":
                            # The day comparison depends on the bad header, the shift match does not.
                            self.assertEqual([line.match for line in sections.roster.lines],
                                             [line.match for line in controls.roster.lines])
                        else:
                            self.assertEqual(getattr(sections, other), getattr(controls, other))

        signal = supplied["signals"]
        row, = signal.rows
        supplied["signals"] = replace(signal, ref="", rows=(row, replace(row, reset="自动复位"), None))
        _, sections = self.reports(self.asset.pk, **supplied)
        self.assertFalse(sections.signals.catalog.prepared.header.valid)
        self.assertEqual(sections.signals.catalog.conflicts[0].positions, (1, 2))
        self.assertEqual(sections.signals.items[0].rank, 1)
        self.assertEqual(replace(sections, signals=None), replace(controls, signals=None))

    def test_calendar_hints_only_for_maintenance(self):
        maintenance, inspection = self.joint_draft("M01", "O01")
        self.applicable(maintenance, inspection)
        rest_day = dict(CALENDAR, first_due=at(10, 10))
        self.maintain(TriggerChange(maintenance, "save", rest_day))
        inspection_values = dict(rest_day, rule="calendar", frequency="weekly")
        self.inspect_save(TriggerChange(inspection, "save", inspection_values))

        _, sections = self.reports(self.asset.pk, calendar=candidates()["calendar"])
        service, check = sections.calendar.lines
        self.assertEqual((service.item.gap.item_id, check.item.gap.item_id), (maintenance, inspection))
        self.assertEqual((service.first.day.day, check.first.day.day), (jan(10), jan(10)))
        self.assertEqual(service.hint.target.day, jan(11))
        self.assertIsNone(check.hint)

    def test_calendar_without_roster(self):
        self.device_a()
        calendar = candidates()["calendar"]
        calendar.rows[2] = replace(calendar.rows[2], work=False)
        _, sections = self.reports(self.asset.pk, calendar=calendar)
        self.assertIsNone(sections.roster)
        _, maintenance, inspection = sections.calendar.lines
        self.assertEqual((maintenance.item.gap.item_id, inspection.item.gap.item_id), (self.m03, self.o01))
        for line in (maintenance, inspection):
            self.assertEqual(line.first.day.day, jan(11))
            self.assertIs(line.first.day.work, False)
            self.assertIsNone(line.hint)

    def test_roster_without_calendar(self):
        self.device_a()
        _, sections = self.reports(self.asset.pk, roster=candidates()["roster"])
        self.assertIsNone(sections.calendar)
        self.assertEqual([line.item.schedule.item_id for line in sections.roster.lines], [self.m03, self.o01])
        for line in sections.roster.lines:
            self.assertEqual(line.match.day, jan(10))
            self.assertEqual(line.days.state, "not_provided")

    def test_bad_documents_without_draft(self):
        asset_id = self.make_asset("B").pk
        invalid = replace(candidates()["documents"], ref="", rows=())
        src, sections = self.reports(asset_id, documents=invalid)
        control, absent = self.reports(asset_id)
        self.assertEqual(src.gaps.current.gaps[0].code, "create_draft")
        self.assertEqual(src.gaps, control.gaps)
        self.assertFalse(sections.documents.catalog.data.header.valid)
        self.assertEqual(sections.documents.quality_state, "invalid_header")
        self.assertIsNone(absent.documents)
