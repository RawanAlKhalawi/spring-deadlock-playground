#!/usr/bin/env python3
"""Turn a PredLock run (transaction model + candidates) into replay cases.

Every statement becomes executable SQL on a generic schema in which each table
has a primary key `id`, a value column `v`, and any filter column used by the
model. Both transactions use the parameter value of the solver's assignment
(sym_* = 1), so they touch the same row, and an INSERT creates a fresh row.
Each transaction first runs up to its first cycle statement (and so holds that
lock), and then runs the rest.
"""
import json, re, sys, collections

model_file, cand_file, out_file = sys.argv[1:4]
model = {t["id"]: t for t in json.load(open(model_file))["transactions"]}
for t in model.values():
    t["statements"] = [s for s in t["statements"] if s.get("tableNames")]
cands = json.load(open(cand_file))["phase2Cycles"]

def table(s):
    return s["tableNames"][0]

def filter_col(s):
    m = re.match(r"\s*(\w+)\s*=\s*\?", s.get("queryConditions") or "")
    return m.group(1) if m else "id"

def to_sql(s, fresh):
    t, typ, col = table(s), s["type"], filter_col(s)
    if typ == "SELECT":
        return f"SELECT * FROM `{t}` WHERE `{col}` = 1"
    if typ == "UPDATE":
        return f"UPDATE `{t}` SET v = v + 1 WHERE `{col}` = 1"
    if typ == "DELETE":
        return f"DELETE FROM `{t}` WHERE `{col}` = 1"
    if typ == "INSERT":
        return f"INSERT INTO `{t}` (id, v) VALUES ({fresh}, 0)"
    raise ValueError(typ)

def base(tid):
    return tid[:-len("_instance2")] if tid.endswith("_instance2") else tid

def first_cycle_index(stmts, cyc_stmts):
    for i, s in enumerate(stmts):
        for c in cyc_stmts:
            if s["type"] == c["type"] and table(s) == c["table"] and \
               s["triggeringCodeLocation"].split(" (line")[0] in c["triggeringCode"]:
                return i
    return 0

cases = []
for d in cands:
    cyc = d["cycle"]
    order = []
    for c in cyc:
        if c["transaction"] not in order:
            order.append(c["transaction"])
    if len(order) == 1:
        order.append(order[0] + "_instance2")
    txs = []
    for k, tid in enumerate(order[:2]):
        stmts = model[base(tid)]["statements"]
        mine = [c for c in cyc if c["transaction"] == tid] or [c for c in cyc if base(c["transaction"]) == base(tid)]
        cut = first_cycle_index(stmts, mine[:1])
        sql = [to_sql(s, 1000 + 10 * k + j) for j, s in enumerate(stmts)]
        txs.append((";".join(sql[:cut + 1]), ";".join(sql[cut + 1:])))
    cols = collections.defaultdict(set)
    for tid in order[:2]:
        for s in model[base(tid)]["statements"]:
            c = filter_col(s)
            cols[table(s)].add(c) if c != "id" else cols[table(s)]
    setup = []
    for t, extra in sorted(cols.items()):
        ex = "".join(f", `{c}` BIGINT, KEY (`{c}`)" for c in sorted(extra))
        setup += [f"DROP TABLE IF EXISTS `{t}`",
                  f"CREATE TABLE `{t}` (id BIGINT PRIMARY KEY, v INT DEFAULT 0{ex}) ENGINE=InnoDB",
                  f"INSERT INTO `{t}` (id, v{''.join(', `'+c+'`' for c in sorted(extra))}) VALUES "
                  + ", ".join(f"({i}, 0{', 1' * len(extra)})" for i in (1, 2, 3))]
    cases.append({"id": f"BLC-{d['id']}",
                  "class": ", ".join(sorted({c['table'] for c in cyc})),
                  "transactions": [base(t) + (" (2nd)" if t.endswith("_instance2") else "") for t in order[:2]],
                  "setup": setup,
                  "t1": [x for x in txs[0] if x], "t2": [x for x in txs[1] if x]})
json.dump(cases, open(out_file, "w"), indent=1)
print(len(cases), "cases written to", out_file)
