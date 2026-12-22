from collections.abc import Callable
from threading import get_ident
from unittest.mock import patch

from django.db import connection, transaction

from .. import activation_consistency, asset_plan_signals
from ..asset_plan_activation_gaps import read_plan_activation_gaps
from ..signal_report import SignalReport
from .signal_fixtures import sig01
from .signal_plan_fixtures import SignalPlanFixture
from .test_document_races import independent_commits, transaction_mode
from .test_document_transactions import settings
from .test_simulation_read_races import interleave


def backend_pid():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_backend_pid()")
        return cursor.fetchone()[0]


class SignalRaceFixture(SignalPlanFixture):
    def setUp(self):
        super().setUp()
        self.candidate = sig01()

    def read_signals(self) -> SignalReport:
        self.assertTrue(hasattr(asset_plan_signals, "preflight_plan_signals"))
        return asset_plan_signals.preflight_plan_signals(self.asset.pk, candidate=self.candidate)

    def check_change(self, write: Callable[[], None]) -> tuple[SignalReport, SignalReport, SignalReport]:
        before = self.read_signals()
        reader, reader_pid = get_ident(), backend_pid()
        standalone = self.mode == "standalone"
        attempts, commits, points = [], [], []
        real_read = activation_consistency._read_once
        real_point = activation_consistency._point

        def commit():
            with transaction.atomic():
                pid = backend_pid()
                self.assertNotEqual(pid, reader_pid)
                write()
                transaction.on_commit(lambda: commits.append(pid))

        def point(pk):
            result = real_point(pk)
            if get_ident() == reader:
                points.append(result)
            return result

        def observe(pk):
            if get_ident() != reader:
                return real_read(pk)
            if standalone:
                self.assertEqual(settings(), (False, "repeatable read", "on"))
            elif not attempts:
                # The initial point is complete, including the historical templates.
                self.assertEqual(len(points), 1)
                run(commit)
            result = real_read(pk)
            self.assertEqual(len(commits), 1)
            attempts.append(result)
            return result

        with transaction_mode(self.mode):
            initial = settings()
            self.assertEqual(initial, (standalone, "read committed", "off"))
            with patch.object(activation_consistency, "_read_once", observe):
                if standalone:
                    # interleave releases the writer only after the asset SELECT executes.
                    during = interleave(self.read_signals, commit, "assets_asset")
                else:
                    with independent_commits() as run, patch.object(activation_consistency, "_point", point):
                        during = self.read_signals()
            self.assertEqual(settings(), initial)

        fresh = self.read_signals()
        self.assertEqual(len(attempts), 1 if standalone else 2)
        self.assertEqual(len(commits), 1)
        self.assertNotEqual(before, fresh)
        self.assertEqual(during, before if standalone else fresh)
        self.assertEqual(fresh.gaps, read_plan_activation_gaps(self.asset.pk))
        for facts, baseline in attempts:
            self.assertEqual(activation_consistency.build_report(facts, baseline), during.gaps)
        return before, during, fresh
