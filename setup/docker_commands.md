# Docker setup commands

All commands are for PowerShell on Windows with Docker Desktop (WSL 2). Run **one database at a time**, and give Docker at least 10 GB of memory and 4 CPUs in Docker Desktop → Settings → Resources.

The passwords below are local test values for throw-away containers. Change them in `CONFIG` at the top of `code/benchmark.py` if you use different ones.

## Oracle AI Database 26ai Free

### 1. Start the container
Port 1522 on the host is mapped to Oracle's 1521 because 1521 was already used on the test machine. Use 1521 if yours is free, and change `dsn` in `CONFIG` to match.
```powershell
docker run -d --name oracle23ai --cpus=4 --memory=8g -p 1522:1521 -e ORACLE_PWD=AdminPass_123 container-registry.oracle.com/database/free:latest
docker logs -f oracle23ai
```
Wait for `DATABASE IS READY TO USE!`, then press `Ctrl + C` (this only stops the log view).

### 2. Give Oracle a vector memory pool (one time)
The HNSW index lives in a dedicated memory pool that is off by default.
```powershell
docker exec -it oracle23ai sqlplus / as sysdba
```
At the `SQL>` prompt:
```sql
ALTER SYSTEM SET vector_memory_size=1G SCOPE=SPFILE;
EXIT
```
Restart so the setting applies, and wait for `DATABASE IS READY TO USE!` again:
```powershell
docker restart oracle23ai
docker logs -f oracle23ai
```

### 3. Create the benchmark user (one time)
```powershell
docker exec -it oracle23ai sqlplus sys/AdminPass_123@localhost:1521/FREEPDB1 as sysdba
```
```sql
CREATE USER vecuser IDENTIFIED BY VecPass_123 QUOTA UNLIMITED ON USERS;
GRANT DB_DEVELOPER_ROLE TO vecuser;
SHOW PARAMETER vector_memory_size
EXIT
```
`SHOW PARAMETER` must show `1G`.

(Steps 2 and 3 can alternatively be done with `python setup/oracle_setup.py`, see that file.)

### 4. Check the connection from Python
```powershell
python -c "import oracledb; c=oracledb.connect(user='vecuser',password='VecPass_123',dsn='localhost:1522/FREEPDB1'); print('connected', c.version)"
```

### 5. Stop / start later
```powershell
docker stop oracle23ai
docker start oracle23ai      # wait for "DATABASE IS READY TO USE!" in docker logs before running the benchmark
```
Running the benchmark too soon after `docker start` gives `DPY-6001: Service "FREEPDB1" is not registered`; wait and retry.

## MongoDB 9.0.8 (Atlas local, with login enabled)

Login is enabled so the read-only user test is meaningful.
```powershell
docker run -d --name mongodb --cpus=4 --memory=8g -p 27017:27017 -e MONGODB_INITDB_ROOT_USERNAME=root -e MONGODB_INITDB_ROOT_PASSWORD=RootPass_123 mongodb/mongodb-atlas-local:latest
docker ps
```
Wait until `docker ps` shows `(healthy)`, then check the connection and version:
```powershell
python -c "import pymongo; c=pymongo.MongoClient('mongodb://root:RootPass_123@localhost:27017/?directConnection=true&authSource=admin'); print(c.server_info()['version'])"
```
It should print `9.0.8`.

## Switching between the databases
```powershell
docker stop oracle23ai
docker start mongodb         # wait for (healthy)
```
and the reverse for Oracle.

## Monitoring and clean-up
```powershell
docker ps -a
docker stats --no-stream
docker rm -f oracle23ai mongodb     # deletes the containers and all data inside them
```
