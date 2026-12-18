from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from queue import Queue
from threading import Barrier
from time import monotonic, sleep

from django.db import connection, connections, transaction
from openpyxl import Workbook


def catalog_bytes(*, daily_id="001", description="清洁", omit_other=False) -> bytes:
    workbook = Workbook(write_only=True)
    for cadence, row in (
        ("Daily", (daily_id, description, "Operator")),
        ("Weekly", ("Straße", "紧固", "Maintenance")),
        ("Monthly", ("M-1", "润滑", "Maintenance")),
        ("Other", ("O-1", "观察", "Operator")),
    ):
        if omit_other and cadence == "Other":
            continue
        sheet = workbook.create_sheet(f"Checklist - {cadence}")
        sheet.append(("Task ID", "Task Description\nCN", "Responsible"))
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def race(first, second):
    """Run on independent connections, including a bounded wait for the peer."""
    ready = Barrier(2, timeout=10)

    def worker(action):
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SET statement_timeout = '10s'")
            ready.wait()
            return action()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, action) for action in (first, second)]
        return [future.result(timeout=20) for future in futures]


def while_locked(first, second):
    """Keep the winner uncommitted until PostgreSQL sees the other transaction waiting."""
    ready = Queue()

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '6s'")
                cursor.execute("SET statement_timeout = '10s'")
                cursor.execute("SELECT pg_backend_pid()")
                ready.put(cursor.fetchone()[0])
            return second()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            first()
            future = pool.submit(worker)
            pid = ready.get(timeout=5)
            deadline = monotonic() + 4
            with connection.cursor() as cursor:
                while True:
                    cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                    if cursor.fetchone()[0]:
                        break
                    if future.done():
                        raise AssertionError("Competing operation completed before lock release") from future.exception()
                    if monotonic() >= deadline:
                        raise AssertionError("No lock wait observed")
                    sleep(0.01)
        return future.result(timeout=10)
