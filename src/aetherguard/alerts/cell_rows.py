"""One cell's row out of a day's table without reading the table again.

A run's tables are one parquet row group each, so a filtered read of a single cell unpacks about 70 MB of reasons and
contributions. The first read of a file therefore keeps it in memory as compressed blocks of `BLOCK_ROWS` rows, and a lookup
unpacks one block, which is kept for the next lookup: neighbouring cells lie together. A file that changes on disk is packed again.
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

BLOCK_ROWS = 256
MAX_TABLES = 24          # two run days: the alert table (live and store copy), three leads, their features, the snow share

Stamp = tuple[int, int]


def file_stamp(path: Path) -> Stamp:
    info = path.stat()
    return info.st_mtime_ns, info.st_size


class PackedTable:
    def __init__(self, path: Path) -> None:
        table = pq.read_table(path).combine_chunks()
        self.names = table.column_names
        self.places = {int(cell): place for place, cell in reversed(list(enumerate(table["cell_id"].to_pylist())))}
        self.open_block: tuple[int, list[dict]] = (-1, [])
        sink = pa.BufferOutputStream()
        with pa.ipc.new_file(sink, table.schema, options=pa.ipc.IpcWriteOptions(compression="zstd")) as writer:
            writer.write_table(table, max_chunksize=BLOCK_ROWS)
        self.buffer = sink.getvalue()

    def row(self, cell_id: int, columns: list[str] | None) -> pd.Series | None:
        place = self.places.get(int(cell_id))
        if place is None:
            return None
        block, offset = divmod(place, BLOCK_ROWS)
        held, rows = self.open_block                      # one assignment and one read, so threads may share the table
        if held != block:
            rows = pa.ipc.open_file(self.buffer).get_batch(block).to_pandas().to_dict("records")
            self.open_block = (block, rows)
        row = rows[offset]
        if columns is not None:
            row = {c: row[c] for c in ("cell_id", *columns) if c in row}
        return pd.Series(row, name=0)


_tables: OrderedDict[str, tuple[Stamp, PackedTable]] = OrderedDict()
_guard = threading.Lock()
_packing: dict[str, threading.Lock] = {}


def packed(path: Path) -> PackedTable:
    """The table at `path`, packed by the first caller while the others wait for it."""
    key, stamp = str(path), file_stamp(path)
    with _guard:
        lock = _packing.setdefault(key, threading.Lock())
    with lock:
        with _guard:
            held = _tables.get(key)
            if held and held[0] == stamp:
                _tables.move_to_end(key)
                return held[1]
        table = PackedTable(path)
        with _guard:
            _tables[key] = (stamp, table)
            _tables.move_to_end(key)
            while len(_tables) > MAX_TABLES:
                _packing.pop(_tables.popitem(last=False)[0], None)
        return table


def cell_row(path: Path, cell_id: int, columns: list[str] | None = None) -> pd.Series | None:
    """The row of `cell_id` with those of `columns` the table has (default: all); None when there is no such row."""
    return packed(path).row(cell_id, columns)


@lru_cache(maxsize=64)
def _numbers(path: str, stamp: Stamp, columns: tuple[str, ...]) -> pd.DataFrame:
    present = pq.read_schema(path).names
    return pd.read_parquet(path, columns=[c for c in columns if c in present])


def cell_numbers(path: Path, cell_id: int, columns: tuple[str, ...]) -> pd.Series | None:
    """As `cell_row` for a few numeric columns (with `cell_id`) of a table that is one of many: keeps those columns only."""
    frame = _numbers(str(path), file_stamp(path), columns)
    found = np.flatnonzero(frame["cell_id"].to_numpy() == cell_id)
    return frame.iloc[int(found[0])] if found.size else None
