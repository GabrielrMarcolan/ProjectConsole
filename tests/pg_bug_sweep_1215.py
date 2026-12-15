"""Runs tests/test_mobile_bug_sweep_1215.py on a real PostgreSQL 18: a throwaway cluster on port 54329
(never 5432) in a temporary folder, deleted afterwards. Aborts when C: has under 1 GB free.

    python tests/pg_bug_sweep_1215.py

Every ``LSHDatabase(path)`` the tests make becomes a fresh database on that cluster."""
import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PG_BIN = Path(os.environ.get("LSH_PG_BIN", r"C:\Program Files\PostgreSQL\18\bin"))
PORT = 54329
MIN_FREE = 1 << 30


def main() -> int:
    free = shutil.disk_usage(tempfile.gettempdir()).free
    if free < MIN_FREE:
        print(f"DISK GUARD: only {free >> 20} MB free, aborting")
        return 2
    folder = Path(tempfile.mkdtemp(prefix="lsh_pg1215_"))
    data, log = folder / "data", folder / "pg.log"
    code = 1
    try:
        subprocess.run([str(PG_BIN / "initdb"), "-D", str(data), "-U", "lshtest", "-A", "trust", "-E", "UTF8",
                        "--locale=C"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(data), "-l", str(log), "-w", "-o",
                        f"-p {PORT} -c listen_addresses=localhost -c max_connections=300 -c fsync=off", "start"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        code = run_tests()
    finally:
        subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(data), "stop", "-m", "fast"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(folder, ignore_errors=True)
    return code


def run_tests() -> int:
    sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "app"), str(ROOT)]
    import _sandbox  # noqa: F401
    import psycopg
    import database

    counter = itertools.count(1)
    original = database.LSHDatabase.__init__

    def init(self, db_path=None, *, dsn=None, **kwargs):
        if dsn is None:
            name = f"lshbs{os.getpid()}_{next(counter)}"
            with psycopg.connect(f"host=localhost port={PORT} user=lshtest dbname=postgres",
                                 autocommit=True) as con:
                con.execute(f'CREATE DATABASE "{name}"')
            dsn = f"postgresql://lshtest@localhost:{PORT}/{name}"
            kwargs["sslmode"] = "disable"
        original(self, None, dsn=dsn, **kwargs)

    database.LSHDatabase.__init__ = init
    import test_mobile_bug_sweep_1215 as module
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
