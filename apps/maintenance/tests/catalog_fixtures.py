from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier

from django.db import connections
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
