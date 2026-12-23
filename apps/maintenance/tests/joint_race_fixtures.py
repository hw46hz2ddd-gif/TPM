"""Record the reader's actual evidence and independently committed changes."""

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from functools import wraps
from threading import get_ident
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, transaction

from .. import activation_consistency as service
from .. import read_evidence
from ..activation_baseline import Baseline
from ..asset_plan_candidates import JointReport, preflight_plan_candidates
from ..asset_plan_readiness import DraftFacts
from ..document_source import Ledger
from ..simulation_consistency import _chain
from .joint_plan_fixtures import JointPlanFixture
from .signal_race_fixtures import backend_pid
from .test_document_races import independent_commits, transaction_mode
from .test_document_transactions import settings
from .test_simulation_read_races import interleave


@dataclass(frozen=True)
class Trace:
    before: JointReport
    during: JointReport | None
    fresh: JointReport
    attempts: tuple[tuple[DraftFacts, Baseline], ...]
    points: tuple[service._Point, ...]
    ledgers: tuple[Ledger, ...]
    commits: tuple[int, ...]
    error: ValidationError | None
    queries: tuple[str, ...]


class JointRaceFixture(JointPlanFixture):
    def check_evidence(self, actual: read_evidence.ReadEvidence, point: service._Point):
        coordinates = point.coordinates
        draft = coordinates.draft
        self.assertEqual(actual.drafts, [
            (draft.asset, draft.draft_id, draft.draft_number, draft.catalog_id, draft.approval_id),
        ])
        self.assertEqual(actual.review_numbers, [(draft.round_no, draft.review_number)] * 2)
        # Counter IDs, numbers, tail IDs and the pinned review of each batch.
        self.assertCountEqual(actual.sequences, coordinates.sequences)
        effective = {(draft.draft_id, draft.effective)}
        if snapshot := point.baseline.snapshot:
            historical = tuple(sorted((pk, current) for pk, _, current in coordinates.templates))
            effective.add((snapshot.header.version_id, historical))
        self.assertEqual(set(actual.effective), effective)
        (counters, rounds), = actual.chains
        self.assertEqual(_chain(counters, rounds), coordinates.chain)
        self.assertEqual(rounds[-1].payload if rounds else None, point.payload)

    def observe(self, *, inputs: dict[str, object], writes: tuple[Callable[[], None], ...], schedule: str) -> Trace:
        self.assertEqual(schedule, "once")
        write, = writes
        standalone = self.mode == "standalone"
        reader, reader_pid = get_ident(), backend_pid()
        attempts, points, ledgers, commits, queries, records = [], [], [], [], [], []

        def read():
            return preflight_plan_candidates(self.asset.pk, **inputs)

        def commit():
            with transaction.atomic():
                pid = backend_pid()
                self.assertNotEqual(pid, reader_pid)
                with connection.cursor() as cursor:
                    cursor.execute("SELECT current_setting('lock_timeout'), current_setting('statement_timeout')")
                    self.assertEqual(cursor.fetchone(), ("5s", "10s"))
                write()
                transaction.on_commit(lambda: commits.append(pid))

        def record(original, target):
            @wraps(original)
            def wrapped(pk):
                result = original(pk)
                if get_ident() == reader:
                    target.append(result)
                return result
            return wrapped

        original = service._read_once

        @wraps(original)
        def attempt(pk):
            if get_ident() != reader:
                return original(pk)
            if standalone:
                self.assertEqual(settings(), (False, "repeatable read", "on"))
            elif not attempts:
                self.assertEqual(len(points), 1)
                self.assertEqual(len(ledgers), int(inputs.get("documents") is not None))
                run(commit)
            # Reuse the checked read's own collector. Standalone has none.
            with read_evidence.collect() if standalone else nullcontext(read_evidence.current.get()) as evidence:
                result = original(pk)
                attempts.append(result)
                records.append(evidence)
            self.assertEqual(len(commits), 1)
            return result

        def sql(execute, statement, params, many, context):
            result = execute(statement, params, many, context)
            queries.append(statement)
            return result

        before = read()
        old = service._point(self.asset.pk) if standalone else None
        during = error = None
        with transaction_mode(self.mode):
            initial = settings()
            self.assertEqual(initial, (standalone, "read committed", "off"))
            with (
                independent_commits() if not standalone else nullcontext() as run,
                connection.execute_wrapper(sql),
                patch.object(service, "_point", record(service._point, points)),
                patch.object(service, "read_ledger", record(service.read_ledger, ledgers)),
                patch.object(service, "_read_once", attempt),
            ):
                try:
                    during = interleave(read, commit, "assets_asset") if standalone else read()
                except ValidationError as exc:
                    error = exc
            self.assertEqual(settings(), initial)

        fresh = read()
        # The writer commits before the first READ COMMITTED facts, or just
        # after the asset SELECT established the standalone reader's snapshot.
        for evidence, (_, baseline) in zip(records, attempts, strict=True):
            expected = old if standalone else points[-1]
            self.assertEqual(baseline, expected.baseline)
            self.check_evidence(evidence, expected)
        return Trace(before, during, fresh, tuple(attempts), tuple(points), tuple(ledgers), tuple(commits),
                     error, tuple(queries))
