# SEG2102 benchmark: Oracle 23ai vs MongoDB vector search (HNSW, SIFT1M)

Untested against your exact versions: check commands against the docs of what you install, and record the versions in the report.

## 1. Install
    pip install numpy pandas matplotlib python-docx python-oracledb pymongo psutil

## 2. Dataset (SIFT1M, TEXMEX corpus)
Download ftp://ftp.irisa.fr/local/texmex/corpus/sift.tar.gz, extract so that ./sift/sift_base.fvecs and ./sift/sift_query.fvecs exist.

## 3. Start the databases (identical limits; run ONE at a time)
    # Oracle 23ai Free
    docker run -d --name oracle23ai --cpus=4 --memory=8g -p 1521:1521 -e ORACLE_PWD=AdminPass_123 container-registry.oracle.com/database/free:latest
    # then in SQL*Plus as sysdba (and restart the container): ALTER SYSTEM SET vector_memory_size=2G SCOPE=SPFILE;
    # then as system, in FREEPDB1:
    #   CREATE USER vecuser IDENTIFIED BY VecPass_123 QUOTA UNLIMITED ON USERS;
    #   GRANT DB_DEVELOPER_ROLE, CREATE VECTOR INDEX TO vecuser;   -- check privilege names for your release

    # MongoDB with vector search (Atlas local)
    docker run -d --name mongodb --cpus=4 --memory=8g -p 27017:27017 mongodb/mongodb-atlas-local:latest
    # The read-only user test needs authentication enabled; if your deployment has no auth, the test will report "allowed" - then enable auth and rerun.
Edit CONFIG at the top of benchmark.py if your passwords/ports/container names differ.

## 4. Run (static + dynamic + access tests; takes hours at 1M, so start with --sizes 100000)
    python benchmark.py --db oracle --sift-dir ./sift
    python benchmark.py --db mongo  --sift-dir ./sift
Dynamic runs use search-effort 95 (Oracle) and numCandidates 200 (MongoDB); change `eff` near the bottom of benchmark.py to the setting that gave ~0.95 recall in your static results.

## 5. Figures and report
    python make_figures.py
    python build_report.py --repo https://github.com/<you>/<repo> --out Section5_Section6.docx
build_report.py computes all numbers, winners, tables and figures from ./results and writes the finished Sections 5 and 6.
Upload this folder (code + results CSVs) to a public GitHub repo and use its link above.
