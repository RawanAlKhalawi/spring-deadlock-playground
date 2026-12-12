#!/usr/bin/env python3
"""Replay a reported deadlock on a real lock-based database (MySQL or MariaDB, InnoDB).

Each case gives the setup SQL and the statements of two transactions, T1 and T2.
The harness runs them on two connections and forces the interleaving
    T1 s1, T2 s1, T1 s2, T2 s2, ...
with a short pause between steps, so that each transaction holds its first lock
before requesting the next. It tries both orders (T1 first, T2 first) and every
isolation level given, and records whether the database reports a deadlock.

Usage:
    pip install pymysql
    python3 replay.py --cases cases.json --host 127.0.0.1 --port 3306 \
        --user root --password secret --database deadlock_replay --out results.csv
"""
import argparse, csv, json, threading, time
import pymysql

LEVELS = ["SERIALIZABLE", "REPEATABLE READ", "READ COMMITTED"]

def connect(a):
    return pymysql.connect(host=a.host, port=a.port, user=a.user, password=a.password,
                           database=a.database, unix_socket=a.socket or None, autocommit=False)

def setup(a, case):
    c = connect(a)
    with c.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for sql in case["setup"]:
            cur.execute(sql)
    c.commit(); c.close()

def worker(conn, stmts, gates, outcome, name):
    try:
        with conn.cursor() as cur:
            for i, step in enumerate(stmts):
                gates[i].wait()
                for sql in step.split(";"):
                    if sql.strip():
                        cur.execute(sql)
        conn.commit()
        outcome[name] = "committed"
    except pymysql.err.OperationalError as e:
        code = e.args[0]
        outcome[name] = {1213: "deadlock", 1205: "lock-wait-timeout"}.get(code, f"error {code}")
        try: conn.rollback()
        except Exception: pass
    except Exception as e:
        outcome[name] = f"error {e}"

def run_once(a, case, level, first):
    setup(a, case)
    conns = {}
    for t in ("t1", "t2"):
        conns[t] = connect(a)
        with conns[t].cursor() as cur:
            cur.execute(f"SET SESSION TRANSACTION ISOLATION LEVEL {level}")
            cur.execute(f"SET SESSION innodb_lock_wait_timeout = {a.timeout}")
        conns[t].begin()
    order = ["t1", "t2"] if first == "t1" else ["t2", "t1"]
    n = max(len(case["t1"]), len(case["t2"]))
    gates = {t: [threading.Event() for _ in range(n)] for t in order}
    outcome = {}
    threads = [threading.Thread(target=worker, args=(conns[t], case[t], gates[t], outcome, t)) for t in order]
    for th in threads: th.start()
    for i in range(n):
        for t in order:
            gates[t][i].set()
            time.sleep(a.gap)
    for th in threads: th.join(a.timeout + 5)
    for c in conns.values():
        try: c.close()
        except Exception: pass
    if "deadlock" in outcome.values(): return "DEADLOCK", outcome
    if "lock-wait-timeout" in outcome.values(): return "TIMEOUT", outcome
    if all(v == "committed" for v in outcome.values()): return "NO_DEADLOCK", outcome
    return "ERROR", outcome

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cases", required=True); p.add_argument("--out", default="results.csv")
    p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=3306)
    p.add_argument("--socket", default=""); p.add_argument("--user", default="root")
    p.add_argument("--password", default=""); p.add_argument("--database", default="deadlock_replay")
    p.add_argument("--levels", default=",".join(LEVELS))
    p.add_argument("--gap", type=float, default=0.5, help="pause between steps, in seconds")
    p.add_argument("--timeout", type=int, default=5, help="innodb_lock_wait_timeout, in seconds")
    a = p.parse_args()
    cases = json.load(open(a.cases))
    rows = []
    for case in cases:
        for level in a.levels.split(","):
            results = [run_once(a, case, level, f) for f in ("t1", "t2")]
            verdict = "DEADLOCK" if any(r[0] == "DEADLOCK" for r in results) else results[0][0]
            rows.append({"case": case["id"], "class": case.get("class", ""), "transactions": " | ".join(case.get("transactions", [])),
                         "manual_verdict": case.get("manual_verdict", ""), "isolation": level,
                         "replay": verdict, "details": json.dumps([r[1] for r in results])})
            print(f'{case["id"]:<28} {level:<16} {verdict}')
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)

if __name__ == "__main__":
    main()
