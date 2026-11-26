import argparse, array, csv, json, os, subprocess, threading, time
import numpy as np

CONFIG = dict(
    oracle=dict(user="vecuser", password="VecPass_123", dsn="localhost:1522/FREEPDB1",
                admin_user="system", admin_password="AdminPass_123", container="oracle23ai"),
    mongo=dict(uri="mongodb://root:RootPass_123@localhost:27017/?directConnection=true&authSource=admin",
            host_uri="mongodb://localhost:27017/?directConnection=true", db="vecbench",
            container="mongodb"),
    K=10, M=16, EF_CONSTRUCTION=200, N_QUERIES=1000, WARMUP=100, RUNS=5, SEED=42,
    # search-effort sweep: Oracle = TARGET ACCURACY (%), MongoDB = numCandidates
    ORACLE_EFFORT=[40, 50, 60, 70, 80, 90, 95, 99], MONGO_EFFORT=[10, 12, 15, 20, 50, 100, 200, 400],
    DYN_BASE=500_000, DYN_BATCH=5_000, DYN_BATCHES=10,
)
OUT = "results"; os.makedirs(OUT, exist_ok=True)

# ---------- dataset helpers ----------
def read_fvecs(p):
    a = np.fromfile(p, dtype=np.int32); d = a[0]
    return a.reshape(-1, d + 1)[:, 1:].copy().view(np.float32)

def exact_topk(base, ids, queries, k=10, chunk=100_000):
    """Brute-force L2 ground truth for the *current* collection."""
    best_d = np.full((len(queries), k), np.inf, np.float32); best_i = np.zeros((len(queries), k), np.int64)
    qn = (queries ** 2).sum(1)[:, None]
    for s in range(0, len(base), chunk):
        b = base[s:s + chunk]
        d = qn - 2 * queries @ b.T + (b ** 2).sum(1)[None, :]
        cd = np.concatenate([best_d, d], 1); ci = np.concatenate([best_i, np.broadcast_to(ids[s:s + chunk], d.shape)], 1)
        o = np.argpartition(cd, k - 1, 1)[:, :k]
        best_d = np.take_along_axis(cd, o, 1); best_i = np.take_along_axis(ci, o, 1)
    return best_i

def recall_at_k(found, truth, k=10):
    return float(np.mean([len(set(f[:k]) & set(t[:k])) / k for f, t in zip(found, truth)]))

# ---------- resource sampling (docker stats) ----------
class Sampler(threading.Thread):
    def __init__(self, container, every=1.0):
        super().__init__(daemon=True); self.c, self.every, self.stop_ev = container, every, threading.Event(); self.cpu, self.mem = [], []
    def run(self):
        while not self.stop_ev.is_set():
            try:
                o = subprocess.check_output(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}|{{.MemUsage}}", self.c], text=True).strip()
                cpu, mem = o.split("|"); self.cpu.append(float(cpu.strip("%")))
                m = mem.split("/")[0].strip(); f = {"KiB": 1/1024, "MiB": 1, "GiB": 1024}
                for u, mult in f.items():
                    if m.endswith(u): self.mem.append(float(m[:-len(u)]) * mult)
            except Exception: pass
            self.stop_ev.wait(self.every)
    def result(self):
        self.stop_ev.set(); return dict(cpu_avg=float(np.mean(self.cpu)) if self.cpu else None, mem_peak_mb=max(self.mem) if self.mem else None)

# ---------- DB adapters ----------
class OracleDB:
    name = "oracle"
    def __init__(self):
        import oracledb; self.o = oracledb; c = CONFIG["oracle"]; self.cfg = c
        self.conn = oracledb.connect(user=c["user"], password=c["password"], dsn=c["dsn"]); self.cur = self.conn.cursor()
        self.container = c["container"]; self.effort_list = CONFIG["ORACLE_EFFORT"]
    def reset(self):
        for s in ("DROP INDEX vidx", "DROP TABLE vecs PURGE"):
            try: self.cur.execute(s)
            except Exception: pass
        self.cur.execute("CREATE TABLE vecs (id NUMBER PRIMARY KEY, embedding VECTOR(128, FLOAT32))")
    def insert(self, ids, vecs, bs=5000):
        for s in range(0, len(ids), bs):
            self.cur.executemany("INSERT INTO vecs VALUES (:1, :2)", [(int(i), array.array("f", v.tolist())) for i, v in zip(ids[s:s+bs], vecs[s:s+bs])])
        self.conn.commit()
    def update(self, ids, vecs):
        self.cur.executemany("UPDATE vecs SET embedding=:1 WHERE id=:2", [(array.array("f", v.tolist()), int(i)) for i, v in zip(ids, vecs)]); self.conn.commit()
    def delete(self, ids):
        self.cur.executemany("DELETE FROM vecs WHERE id=:1", [(int(i),) for i in ids]); self.conn.commit()
    def count(self): self.cur.execute("SELECT COUNT(*) FROM vecs"); return self.cur.fetchone()[0]
    def build_index(self):  # needs vector_memory_size > 0 in the CDB/PDB (see README)
        self.cur.execute(f"CREATE VECTOR INDEX vidx ON vecs(embedding) ORGANIZATION INMEMORY NEIGHBOR GRAPH DISTANCE EUCLIDEAN "
                         f"WITH TARGET ACCURACY 95 PARAMETERS (TYPE HNSW, NEIGHBORS {CONFIG['M']}, EFCONSTRUCTION {CONFIG['EF_CONSTRUCTION']})")
    def search(self, q, k, effort=None):
        qv = array.array("f", q.tolist())
        sql = (f"SELECT id FROM vecs ORDER BY VECTOR_DISTANCE(embedding, :1, EUCLIDEAN) FETCH "
               + ("EXACT" if effort is None else "APPROX") + f" FIRST {k} ROWS ONLY"
               + ("" if effort is None else f" WITH TARGET ACCURACY {effort}"))
        self.cur.execute(sql, [qv]); return [r[0] for r in self.cur.fetchall()]
    def storage_mb(self):
        self.cur.execute("SELECT NVL(SUM(bytes),0)/1048576 FROM user_segments WHERE segment_name='VECS'"); return float(self.cur.fetchone()[0])
    def access_test(self):
        c = self.cfg; adm = self.o.connect(user=c["admin_user"], password=c["admin_password"], dsn=c["dsn"]).cursor(); res = {}
        for s in (f"DROP USER ro_user CASCADE",):
            try: adm.execute(s)
            except Exception: pass
        adm.execute("CREATE USER ro_user IDENTIFIED BY RoPass_123"); adm.execute("GRANT CREATE SESSION TO ro_user")
        adm.execute(f"GRANT SELECT ON {c['user']}.vecs TO ro_user")
        ro = self.o.connect(user="ro_user", password="RoPass_123", dsn=c["dsn"]).cursor()
        for name, sql, b in (("query", f"SELECT COUNT(*) FROM {c['user']}.vecs", []),
                             ("insert", f"INSERT INTO {c['user']}.vecs VALUES (-1, :1)", [array.array('f', [0.0]*128)]),
                             ("delete", f"DELETE FROM {c['user']}.vecs WHERE id=1", [])):
            try: ro.execute(sql, b); res[name] = "allowed"
            except Exception as e: res[name] = f"denied ({str(e).splitlines()[0][:40]})"
        return res

class MongoDBAdapter:
    name = "mongo"
    def __init__(self):
        import pymongo; from pymongo.operations import SearchIndexModel
        self.pm, self.SIM = pymongo, SearchIndexModel; c = CONFIG["mongo"]; self.cfg = c
        self.client = pymongo.MongoClient(c["uri"]); self.db = self.client[c["db"]]; self.col = None
        self.container = c["container"]; self.effort_list = CONFIG["MONGO_EFFORT"]
    def reset(self):
        self.db.drop_collection("vecs"); self.col = self.db.create_collection("vecs")
    def insert(self, ids, vecs, bs=5000):
        for s in range(0, len(ids), bs):
            self.col.insert_many([{"_id": int(i), "embedding": v.tolist()} for i, v in zip(ids[s:s+bs], vecs[s:s+bs])], ordered=False)
    def update(self, ids, vecs):
        self.col.bulk_write([self.pm.UpdateOne({"_id": int(i)}, {"$set": {"embedding": v.tolist()}}) for i, v in zip(ids, vecs)], ordered=False)
    def delete(self, ids): self.col.delete_many({"_id": {"$in": [int(i) for i in ids]}})
    def count(self): return self.col.count_documents({})
    def build_index(self):
        d = {"fields": [{"type": "vector", "path": "embedding", "numDimensions": 128, "similarity": "euclidean",
                         "hnswOptions": {"maxEdges": CONFIG["M"], "numEdgeCandidates": CONFIG["EF_CONSTRUCTION"]}}]}
        self.col.create_search_index(model=self.SIM(definition=d, name="vidx", type="vectorSearch"))
        while True:  # wait until queryable
            s = [x for x in self.col.list_search_indexes("vidx")]
            if s and s[0].get("queryable"): break
            time.sleep(2)
    def search(self, q, k, effort=None):
        vs = {"index": "vidx", "path": "embedding", "queryVector": q.tolist(), "limit": k}
        vs.update({"exact": True} if effort is None else {"numCandidates": effort})
        return [d["_id"] for d in self.col.aggregate([{"$vectorSearch": vs}, {"$project": {"_id": 1}}])]
    def storage_mb(self):
        s = self.db.command("collStats", "vecs"); return s["storageSize"] / 1048576
    def access_test(self):
        c = self.cfg; adm = self.client[c["db"]]; res = {}
        try: adm.command("dropUser", "ro_user")
        except Exception: pass
        adm.command("createUser", "ro_user", pwd="RoPass_123", roles=[{"role": "read", "db": c["db"]}])
        # requires mongod started with --auth; the connection below authenticates as ro_user
        ro = self.pm.MongoClient(c["uri"], username="ro_user", password="RoPass_123", authSource=c["db"])[c["db"]]["vecs"]
        for name, fn in (("query", lambda: ro.find_one()), ("insert", lambda: ro.insert_one({"_id": -1, "embedding": [0.0]*128})),
                         ("delete", lambda: ro.delete_one({"_id": 1}))):
            try: fn(); res[name] = "allowed"
            except Exception as e: res[name] = f"denied ({type(e).__name__})"
        return res

# ---------- experiments ----------
def timed_queries(db, Q, effort, k):
    lat, out = [], []
    for q in Q:
        t = time.perf_counter(); out.append(db.search(q, k, effort)); lat.append((time.perf_counter() - t) * 1000)
    return np.array(lat), out

def experiment_a(db, base, Q, truth_full, sizes):
    """Static retrieval + scalability + resources."""
    rows, res_rows = [], []
    K, rng = CONFIG["K"], np.random.default_rng(CONFIG["SEED"])
    for n in sizes:
        db.reset(); ids = np.arange(n); db.insert(ids, base[:n])
        truth = exact_topk(base[:n], ids, Q, K)   # recomputed per subset size
        smp = Sampler(db.container); smp.start(); t = time.perf_counter(); db.build_index(); build_s = time.perf_counter() - t
        res = smp.result(); res_rows.append(dict(db=db.name, n=n, index_build_s=build_s, storage_mb=db.storage_mb(), **res))
        for eff in db.effort_list:
            timed_queries(db, Q[:CONFIG["WARMUP"]], eff, K)       # warm-up, discarded
            for run in range(CONFIG["RUNS"]):
                t0 = time.perf_counter(); lat, out = timed_queries(db, Q, eff, K); wall = time.perf_counter() - t0
                rows.append(dict(db=db.name, n=n, effort=eff, run=run, recall=recall_at_k(out, truth, K), mean_ms=lat.mean(),
                                 p95_ms=np.percentile(lat, 95), p99_ms=np.percentile(lat, 99), qps_single=len(Q) / wall))
        # sanity: exact search must agree with ground truth (validation step 4.3.8)
        _, ex = timed_queries(db, Q[:50], None, K); print(db.name, n, "exact-vs-GT recall:", recall_at_k(ex, truth[:50], K))
    return rows, res_rows

def experiment_b(db, base, Q, effort):
    """Dynamic workload: 4 scenarios x 10 batches of 1% (5,000 vectors) on a 500k base."""
    K, nb, bs, B = CONFIG["K"], CONFIG["DYN_BASE"], CONFIG["DYN_BATCH"], CONFIG["DYN_BATCHES"]; rng = np.random.default_rng(CONFIG["SEED"]); rows = []
    for scen in ("insert", "update", "delete", "mixed"):
        db.reset(); cur_ids = np.arange(nb); cur = base[:nb].copy(); db.insert(cur_ids, cur); db.build_index(); next_new = nb
        for b in range(0, B + 1):
            if b > 0:
                op = scen if scen != "mixed" else ("insert", "update", "delete")[b % 3]
                t = time.perf_counter()
                if op == "insert":
                    new_ids = np.arange(next_new, next_new + bs); new = base[new_ids % len(base)]; db.insert(new_ids, new)
                    cur_ids = np.concatenate([cur_ids, new_ids]); cur = np.concatenate([cur, new]); next_new += bs
                elif op == "update":
                    pos = rng.choice(len(cur_ids), bs, replace=False); newv = base[rng.choice(len(base), bs)]; db.update(cur_ids[pos], newv); cur[pos] = newv
                else:
                    pos = rng.choice(len(cur_ids), bs, replace=False); db.delete(cur_ids[pos]); keep = np.ones(len(cur_ids), bool); keep[pos] = False
                    deleted = set(cur_ids[pos].tolist()); cur_ids, cur = cur_ids[keep], cur[keep]
                op_s = time.perf_counter() - t
                # time until the change is visible to ANN search (index sync lag) - probe with first changed vector
                t = time.perf_counter()
                probe = (new[0] if op == "insert" else newv[0] if op == "update" else None)
                if probe is not None:
                    target = int(new_ids[0] if op == "insert" else cur_ids[pos[0]])
                    while target not in db.search(probe, K, effort) and time.perf_counter() - t < 120: time.sleep(0.2)
                visible_s = time.perf_counter() - t
            else: op, op_s, visible_s = "baseline", 0.0, 0.0
            truth = exact_topk(cur, cur_ids, Q, K); lat, out = timed_queries(db, Q, effort, K)
            stale = sum(1 for o in out for x in o if op == "delete" and x in deleted)   # integrity: deleted ids returned?
            rows.append(dict(db=db.name, scenario=scen, batch=b, op=op, changed_pct=b, op_time_s=op_s, visible_lag_s=visible_s,
                             recall=recall_at_k(out, truth, K), mean_ms=lat.mean(), p95_ms=np.percentile(lat, 95),
                             stored_count=db.count(), expected_count=len(cur_ids), stale_results=stale))
    return rows

def write_csv(name, rows):
    if not rows: return
    with open(os.path.join(OUT, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys()); w.writeheader(); w.writerows(rows)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--db", choices=["oracle", "mongo"], required=True)
    ap.add_argument("--sift-dir", default="./sift"); ap.add_argument("--sizes", type=int, nargs="+", default=[100_000, 500_000, 1_000_000])
    ap.add_argument("--skip-dynamic", action="store_true"); ap.add_argument("--only-dynamic", action="store_true")
    ap.add_argument("--dyn-effort", type=int, help="search setting for the dynamic test (Oracle target accuracy / MongoDB numCandidates)")
    a = ap.parse_args()
    if not a.skip_dynamic and a.dyn_effort is None:
        raise SystemExit("Give --dyn-effort N (or use --skip-dynamic).")
    base = read_fvecs(os.path.join(a.sift_dir, "sift_base.fvecs")); allq = read_fvecs(os.path.join(a.sift_dir, "sift_query.fvecs"))
    Q = allq[np.random.default_rng(CONFIG["SEED"]).choice(len(allq), CONFIG["N_QUERIES"], replace=False)]
    db = OracleDB() if a.db == "oracle" else MongoDBAdapter()
    if not a.only_dynamic:
        rows, res_rows = experiment_a(db, base, Q, None, a.sizes)
        write_csv(f"{a.db}_static.csv", rows); write_csv(f"{a.db}_resources.csv", res_rows)
    if not a.skip_dynamic:
        write_csv(f"{a.db}_dynamic.csv", experiment_b(db, base, Q, a.dyn_effort))
    db.reset(); db.insert(np.arange(1000), base[:1000])
    json.dump(db.access_test(), open(os.path.join(OUT, f"{a.db}_access.json"), "w"), indent=2)
    print("done ->", OUT)