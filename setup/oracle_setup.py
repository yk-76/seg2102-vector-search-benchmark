"""
Optional helper for the one-time Oracle setup (the manual SQL in docker_commands.md is the
procedure that was actually used for the reported results; this script automates the same steps).

Usage (container started as in docker_commands.md, host port 1522):
    python setup/oracle_setup.py memory     # sets vector_memory_size=1G (then run: docker restart oracle23ai)
    python setup/oracle_setup.py user       # creates the benchmark user vecuser
    python setup/oracle_setup.py check      # shows vector_memory_size and tests the vecuser login

NOT TESTED against your container: if SYSDBA login from Python fails, use the sqlplus commands instead.
"""
import argparse
import oracledb

ADMIN_PASSWORD = "AdminPass_123"   # must match ORACLE_PWD in docker run
BENCH_USER, BENCH_PASSWORD = "vecuser", "VecPass_123"


def sysdba(dsn):
    return oracledb.connect(user="sys", password=ADMIN_PASSWORD, dsn=dsn, mode=oracledb.AUTH_MODE_SYSDBA)


def set_memory(host, port, size):
    # ALTER SYSTEM must run in the container database root (service FREE), not in the PDB.
    with sysdba(f"{host}:{port}/FREE") as conn:
        conn.cursor().execute(f"ALTER SYSTEM SET vector_memory_size={size} SCOPE=SPFILE")
    print(f"vector_memory_size set to {size} in the SPFILE.")
    print("Now restart the container and wait for 'DATABASE IS READY TO USE!':")
    print("    docker restart oracle23ai")


def create_user(host, port):
    with sysdba(f"{host}:{port}/FREEPDB1") as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM dba_users WHERE username = :u", u=BENCH_USER.upper())
        if cur.fetchone()[0]:
            print(f"User {BENCH_USER} already exists; nothing to do.")
            return
        cur.execute(f"CREATE USER {BENCH_USER} IDENTIFIED BY {BENCH_PASSWORD} QUOTA UNLIMITED ON USERS")
        cur.execute(f"GRANT DB_DEVELOPER_ROLE TO {BENCH_USER}")
    print(f"User {BENCH_USER} created.")


def check(host, port):
    dsn = f"{host}:{port}/FREEPDB1"
    with sysdba(dsn) as conn:
        cur = conn.cursor()
        cur.execute("SELECT value FROM v$parameter WHERE name = 'vector_memory_size'")
        value = int(cur.fetchone()[0])
        print(f"vector_memory_size = {value / 2**30:.1f} GB" + ("   <-- must be above 0" if value == 0 else ""))
    with oracledb.connect(user=BENCH_USER, password=BENCH_PASSWORD, dsn=dsn) as conn:
        print("vecuser connected, database version", conn.version)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["memory", "user", "check"])
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1522, help="host port mapped to the container's 1521")
    ap.add_argument("--size", default="1G", help="vector memory pool size (default 1G)")
    a = ap.parse_args()
    if a.step == "memory":
        set_memory(a.host, a.port, a.size)
    elif a.step == "user":
        create_user(a.host, a.port)
    else:
        check(a.host, a.port)
