"""Record the reader's actual evidence and independently committed changes."""

from collections.abc import Callable
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
from functools import wraps
from threading import get_ident
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, transaction

from .. import activation_consistency as service
from .. import calendar_report, joint_sources, read_evidence
from ..activation_baseline import Baseline
from ..asset_plan_candidates import JointReport, preflight_plan_candidates
from ..asset_plan_readiness import DraftFacts
from ..document_source import Ledger
from ..simulation_consistency import _chain
from .joint_plan_fixtures import JointPlanFixture
from .signal_race_fixtures import backend_pid
from .test_document_races import independent_commits, transaction_mode
from .test_document_transactions import settings
from .test_joint_sources import BUILDERS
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
    pre_points: tuple[service._Point, ...]
    committed: tuple[service._Point, ...]
    committed_ledgers: tuple[Ledger, ...]
    supplements: tuple[DraftFacts, ...]
    prepares: tuple[int, ...]
    summaries: int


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
        expected_writes = {"once": 1, "twice": 2, "asset_aba": 2, "ledger_aba": 2, "mutate": 1, "stable": 0}
        self.assertEqual(len(writes), expected_writes[schedule])
        postgres = connection.vendor == "postgresql"
        standalone = self.mode == "standalone"
        checked = postgres and not standalone
        with_ledger = inputs.get("documents") is not None
        reader, reader_pid = get_ident(), backend_pid() if postgres else None
        attempts, points, ledgers, commits, queries, records = [], [], [], [], [], []
        pre_points, committed, committed_ledgers, facts_read = [], [], [], []

        def read():
            return preflight_plan_candidates(self.asset.pk, **inputs)

        def commit():
            write = writes[len(commits)]
            with transaction.atomic():
                pid = backend_pid()
                self.assertNotEqual(pid, reader_pid)
                with connection.cursor() as cursor:
                    cursor.execute("SELECT current_setting('lock_timeout'), current_setting('statement_timeout')")
                    self.assertEqual(cursor.fetchone(), ("5s", "10s"))
                write()
                transaction.on_commit(lambda: commits.append(pid))
            # Independent controls on the writer after COMMIT, before releasing the reader.
            committed.append(service._point(self.asset.pk))
            if with_ledger:
                committed_ledgers.append(service.read_ledger(self.asset.pk))

        def snapshot_writes():
            for _ in writes:
                commit()

        def record(original, target):
            @wraps(original)
            def wrapped(pk):
                result = original(pk)
                if get_ident() == reader:
                    target.append(result)
                    if target is points:
                        self.assertEqual(result, committed[-1] if committed else initial_point)
                    elif target is ledgers:
                        expected = before.sections.documents.ledger
                        if checked and committed_ledgers:
                            expected = committed_ledgers[-1]
                        self.assertEqual(result, expected)
                        if checked and schedule == "ledger_aba" and len(ledgers) in (1, 2):
                            run(commit)
                return result
            return wrapped

        original = service._read_once

        @wraps(original)
        def attempt(pk):
            if get_ident() != reader:
                return original(pk)
            if postgres and standalone:
                self.assertEqual(settings(), (False, "repeatable read", "on"))
            if checked:
                index = len(attempts)
                # Only the first failed no-document read may have omitted its trailing point.
                if index and not with_ledger:
                    self.assertIn(len(points), (2, 3))
                else:
                    self.assertEqual(len(points), 2 * index + 1)
                self.assertEqual(len(ledgers), (3 * index + 1) if with_ledger else 0)
                pre_points.append(points[-1])
                if schedule == "twice" or (not index and schedule in ("once", "asset_aba")):
                    run(commit)
            # Standalone and SQLite reads have no checked-read collector.
            with nullcontext(read_evidence.current.get()) if checked else read_evidence.collect() as evidence:
                result = original(pk)
                attempts.append(result)
                records.append((evidence, len(commits)))
            if len(attempts) == 1 and (schedule == "mutate" or (checked and schedule == "asset_aba")):
                run(commit)
            return result

        def sql(execute, statement, params, many, context):
            result = execute(statement, params, many, context)
            queries.append(statement)
            return result

        before = read()
        initial_point = service._point(self.asset.pk)
        # For standalone ABA both writes land after the SELECT took its snapshot.
        # Candidate mutation instead waits for the whole first read in every mode.
        snapshot_race = standalone and bool(writes) and schedule != "mutate"
        during = error = None
        with transaction_mode(self.mode):
            initial = settings()
            if postgres:
                self.assertEqual(initial, (standalone, "read committed", "off"))
            with (
                independent_commits() if writes and not snapshot_race else nullcontext() as run,
                ExitStack() as stack,
                connection.execute_wrapper(sql),
                patch.object(service, "_point", record(service._point, points)),
                patch.object(service, "_read_facts", record(service._read_facts, facts_read)),
                patch.object(service, "read_ledger", record(service.read_ledger, ledgers)),
                patch.object(service, "_read_once", attempt),
            ):
                def spy(module, name):
                    return stack.enter_context(patch.object(module, name, wraps=getattr(module, name)))

                preparations = [spy(module, prepare) for module, prepare, _ in BUILDERS.values()]
                builders = {kind: spy(joint_sources, build) for kind, (_, _, build) in BUILDERS.items()}
                summarize = spy(calendar_report, "summarize")
                build = spy(service, "build_report")
                try:
                    during = interleave(read, snapshot_writes, "assets_asset") if snapshot_race else read()
                except ValidationError as exc:
                    error = exc
            self.assertEqual(settings(), initial)

        self.assertEqual(len(commits), len(writes))
        fresh = read()
        if len(attempts) == 2:
            self.assertIsNot(attempts[0][0], attempts[1][0])
            self.assertIsNot(attempts[0][1], attempts[1][1])
        for (evidence, count), (_, baseline) in zip(records, attempts, strict=True):
            expected = committed[count - 1] if checked and count else initial_point
            self.assertEqual(baseline, expected.baseline)
            self.check_evidence(evidence, expected)
        supplements = tuple(fact for fact in facts_read if not any(fact is f for f, _ in attempts))
        prepares = tuple(p.call_count for p in preparations)
        self.assertEqual(prepares, tuple(int(inputs.get(kind) is not None) for kind in BUILDERS))
        self.assertEqual(summarize.call_count, int(during is not None and inputs.get("calendar") is not None))
        self.assertEqual(build.call_count, int(during is not None))
        for kind, builder in builders.items():
            self.assertEqual(builder.call_count, int(during is not None and inputs.get(kind) is not None), kind)
            if builder.call_count:
                self.assertIs(builder.call_args.args[1], during.gaps)
        if during is not None:
            self.assertIs(build.call_args.args[0], attempts[-1][0])
            self.assertIs(build.call_args.args[1], attempts[-1][1])
            if during.sections.roster:
                coverage = during.sections.calendar.coverage if during.sections.calendar else None
                self.assertIs(builders["roster"].call_args.args[2], coverage)
            if with_ledger:
                self.assertIs(during.sections.documents.ledger, ledgers[-2 if checked else -1])
        if checked and with_ledger:
            self.assertEqual(len(points), 2 * len(attempts))
        self.assertEqual(len(ledgers), len(attempts) * (3 if checked else 1) if with_ledger else 0)
        return Trace(before, during, fresh, tuple(attempts), tuple(points), tuple(ledgers), tuple(commits),
                     error, tuple(queries), tuple(pre_points), tuple(committed), tuple(committed_ledgers),
                     supplements, prepares, summarize.call_count)
