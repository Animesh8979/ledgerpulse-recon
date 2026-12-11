"""Write the exception queue in the same column order for every export."""
import csv
from collections.abc import Iterable, Mapping
from typing import Any, TextIO

from ledgerpulse.security import sanitize_csv_cell


def write_exception_csv(stream: TextIO, rows: Iterable[Mapping[str, Any]]) -> None:
    columns = ("category", "order_id", "gateway_txn_id", "payment_method",
               "event_date_utc", "exposure_paise", "exposure_inr", "details")
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: sanitize_csv_cell(row.get(key)) for key in columns})
