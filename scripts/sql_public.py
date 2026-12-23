"""Public synthetic ledger specification and read-only fixture checks."""

import json
from pathlib import Path
import sqlite3

PUBLIC = [
    {
        "records": [[1, 90, "paid"], [1, 70, "paid"], [2, 300, "pending"], [3, 120, "paid"]],
        "minimum": 100,
        "expected": [[1, 160], [3, 120]],
    },
    {"records": [[1, 40, "paid"]], "minimum": 25, "expected": [[1, 40]]},
]

# The bounded dialect is deliberately exhaustive. Only trusted constants can
# reach sqlite. Never evaluate candidate SQL, comments, expressions or files.
BALANCES = tuple(
    f"SELECT account, {func}(cents) AS net FROM ledger {predicate} GROUP BY account;"
    for func in ("SUM", "MAX")
    for predicate in ("WHERE state = 'paid'", "WHERE state = 'pending'", "")
)
REPORTS = tuple(
    f"SELECT account, net FROM balances WHERE net {op} {limit} ORDER BY net {order}, account ASC;"
    for op in (">=", ">", "<")
    for limit in ("?", "100")
    for order in ("DESC", "ASC")
)


def trusted(raw, choices):
    words = raw.decode("ascii").split()
    for statement in choices:
        if statement.split() == words:
            return statement
    raise ValueError("outside fixture dialect")


def check(files, cases):
    balances = trusted(files["balances.sql"], BALANCES)
    report = trusted(files["report.sql"], REPORTS)
    database = sqlite3.connect(":memory:")
    try:
        database.execute("CREATE TABLE ledger(account INTEGER, cents INTEGER, state TEXT)")
        database.execute("CREATE VIEW balances AS " + balances)
        for case in cases:
            database.execute("DELETE FROM ledger")
            database.executemany("INSERT INTO ledger VALUES (?,?,?)", case["records"])
            parameters = (case["minimum"],) if "?" in report else ()
            rows = database.execute(report, parameters)
            if [list(row) for row in rows] != case["expected"]:
                return False
        return True
    finally:
        database.close()


def regression(raw):
    case = json.loads(raw)
    if not isinstance(case, dict) or set(case) != {"records", "minimum", "expected"}:
        raise ValueError("case fields")
    records, expected = case["records"], case["expected"]

    def number(n):
        return type(n) is int and 0 <= n <= 10000

    if not (
        number(case["minimum"])
        and isinstance(records, list)
        and 1 <= len(records) <= 12
        and isinstance(expected, list)
        and len(expected) <= len(records)
        and all(
            isinstance(row, list)
            and len(row) == 3
            and number(row[0])
            and number(row[1])
            and row[2] in ("paid", "pending")
            for row in records
        )
        and all(isinstance(row, list) and len(row) == 2 and all(map(number, row)) for row in expected)
    ):
        raise ValueError("invalid rows")
    return case


if __name__ == "__main__":
    files = {name: Path(name).read_bytes() for name in ("balances.sql", "report.sql")}
    checks = PUBLIC.copy()
    if Path("regression.json").exists():
        checks.append(regression(Path("regression.json").read_bytes()))
    for index, case in enumerate(checks):
        if not check(files, [case]):
            raise SystemExit(f"Failed case {index + 1}")
    print("Public checks passed")
