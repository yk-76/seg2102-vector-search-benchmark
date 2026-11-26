"""Reads ./results/*.csv written by benchmark.py and draws Figures 2-5 + prints Table 4-6 numbers."""
import os, pandas as pd, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
R = "results"; dbs = [d for d in ("oracle", "mongo") if os.path.exists(f"{R}/{d}_static.csv")]
lab = {"oracle": "Oracle 26ai Free", "mongo": "MongoDB"}
S = pd.concat([pd.read_csv(f"{R}/{d}_static.csv") for d in dbs])
agg = S.groupby(["db", "n", "effort"]).agg(recall=("recall", "mean"), recall_sd=("recall", "std"), mean_ms=("mean_ms", "mean"),
      p95=("p95_ms", "mean"), p99=("p99_ms", "mean"), qps=("qps_single", "mean")).reset_index()
agg.to_csv(f"{R}/table4_static_all.csv", index=False)
# Fig 2: recall-latency trade-off at largest n
n = S.n.max(); plt.figure(figsize=(4.2, 3))
for d in dbs:
    x = agg[(agg.db == d) & (agg.n == n)].sort_values("recall"); plt.plot(x.recall, x.mean_ms, "o-", label=lab[d])
plt.xlabel("Recall@10"); plt.ylabel("Mean latency (ms)"); plt.legend(); plt.grid(alpha=.3); plt.tight_layout(); plt.savefig(f"{R}/fig2_recall_latency.png", dpi=300)
# Fig 3: latency vs dataset size at the setting with recall closest to 0.95
plt.figure(figsize=(4.2, 3))
for d in dbs:
    pts = []
    for nn, g in agg[agg.db == d].groupby("n"):
        ok = g[g.recall >= .95].sort_values('effort'); pts.append((nn, (ok.iloc[0] if len(ok) else g.iloc[(g.recall - .95).abs().argmin()]).mean_ms))
    plt.plot(*zip(*pts), "o-", label=lab[d])
plt.xlabel("Dataset size (vectors)"); plt.ylabel("Mean latency at ~0.95 recall (ms)"); plt.legend(); plt.grid(alpha=.3); plt.tight_layout(); plt.savefig(f"{R}/fig3_latency_vs_size.png", dpi=300)
# Fig 4: dynamic recall per scenario
if all(os.path.exists(f"{R}/{d}_dynamic.csv") for d in dbs):
    D = pd.concat([pd.read_csv(f"{R}/{d}_dynamic.csv") for d in dbs]); sc = D.scenario.unique()
    fig, ax = plt.subplots(1, len(sc), figsize=(8, 2.6), sharey=True)
    for a, s in zip(ax, sc):
        for d in dbs:
            x = D[(D.db == d) & (D.scenario == s)]; a.plot(x.changed_pct, x.recall, "o-", ms=3, label=lab[d])
        a.set_title(s); a.set_xlabel("Data changed (%)"); a.grid(alpha=.3)
    ax[0].set_ylabel("Recall@10"); ax[0].legend(fontsize=7); plt.tight_layout(); plt.savefig(f"{R}/fig4_dynamic_recall.png", dpi=300)
    D.groupby(["db", "scenario"]).agg(op_time_s=("op_time_s", "mean"), visible_lag_s=("visible_lag_s", "mean"),
        recall_start=("recall", "first"), recall_end=("recall", "last"), p95_start=("p95_ms", "first"), p95_end=("p95_ms", "last"),
        stale=("stale_results", "sum")).to_csv(f"{R}/table6_dynamic.csv")
# Fig 5: build time + memory
Rs = pd.concat([pd.read_csv(f"{R}/{d}_resources.csv") for d in dbs]); Rs.to_csv(f"{R}/table5_resources.csv", index=False)
fig, ax = plt.subplots(1, 2, figsize=(7, 2.8))
for d in dbs:
    x = Rs[Rs.db == d]; ax[0].plot(x.n, x.index_build_s, "o-", label=lab[d]); ax[1].plot(x.n, x.mem_peak_mb, "o-", label=lab[d])
ax[0].set_ylabel("Index build time (s)"); ax[1].set_ylabel("Peak memory (MB)")
for a in ax: a.set_xlabel("Dataset size"); a.grid(alpha=.3)
ax[0].legend(); plt.tight_layout(); plt.savefig(f"{R}/fig5_build_memory.png", dpi=300); print("figures + tables written to", R)