# PredLock validation scripts

These scripts check PredLock reports after the analyzer runs.

gen_cases.py  Turns each report into a replay test, using the witness of Step A3 (same key in both transactions).
            python3 gen_cases.py deadlock-analyzer-input.json deadlock-candidates.json cases.json

replay.py   Runs the tests on MySQL or MariaDB (InnoDB) with two connections and a forced interleaving.
            pip install pymysql
            python3 replay.py --cases cases.json --user root --password PASS --database dl --out results.csv
            Add --levels SERIALIZABLE to test one level only.
