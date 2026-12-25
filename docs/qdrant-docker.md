# Qdrant — Compose profile on Kiri for Mac

The project now uses the Qdrant HTTP server at `http://127.0.0.1:6333` by default. `compose.yaml` pins `qdrant/qdrant:v1.20.0`, matching the installed Python client's minor version. Vectors persist in the Docker volume `maintidoc-san_qdrant_storage`. Both HTTP (6333) and gRPC (6334) bind only to loopback; the project uses HTTP.

The Phase 7 Mac profile uses the Kiri engine through the Docker-compatible CLI. The deployment guide records an isolated restart and snapshot restoration. [Phase 7 result](phase-07-deployment.md)

## Start and use

From the project root:

```bash
docker --context kiri compose up -d --wait qdrant
docker --context kiri compose ps
curl -f http://127.0.0.1:6333/readyz
uv run maintidoc inventory
uv run streamlit run app.py
```

The [Qdrant dashboard](http://127.0.0.1:6333/dashboard) shows the collections. A new installation also needs `uv sync --locked`, model provisioning and `uv run maintidoc ingest`, as described in the phase guides. No `.env` file or manual export is required for the default connection.

To use another server, export `MAINTIDOC_QDRANT_URL` before starting the CLI, Streamlit or notebook kernel. For offline tests only, `MAINTIDOC_QDRANT_URL=:local:` selects the previous embedded backend. A failed server connection raises an error with the startup command; it never silently switches backend.

## Storage and isolation

- Vectors live in the Docker volume, outside the project folder.
- SQLite catalogs, original PDFs and extracted assets remain in each library's existing `data/` directory.
- Each SQLite catalog records a stable `qdrant_namespace` in `library_settings`. Its text and image collections carry that prefix, separating application, teaching and validation libraries.
- Moving or restoring a catalog retains its namespace. An independent clone needing independent vector data must use a new library/catalog and ingest its corpus.

CLI, notebooks and Streamlit all use `Store`, so this connection applies consistently. Server mode removes the embedded Qdrant lock. Keep ingestion, cleanup and migration coordinated: SQLite and local files remain part of this prototype. This change does not add a distributed metadata service or authentication. Run the teaching notebooks sequentially.

## Existing library migration

Stop owners of the old embedded library and stop ingestion before migration. Migration copies vectors without rerunning encoders, retains embedded files and all document/build IDs, and verifies copied point IDs/payloads after each batch. Rerunning upserts the same point IDs. Later server changes are not synchronized back to the embedded copy.

```bash
uv run maintidoc migrate-qdrant
uv run maintidoc --data-dir data/notebook-phase1-2 migrate-qdrant
uv run maintidoc --data-dir data/phase2-validation migrate-qdrant
uv run maintidoc --data-dir data/ui-preview migrate-qdrant
```

All four migrations were completed on 6 November 2026: [624 copied points, 156 per library](reports/qdrant-docker-migration.json). SQLite catalog copies were saved under `data/backups/before-docker-qdrant/`; original PDFs/assets and embedded vector files were retained. These copies are a migration safeguard, not a complete live backup policy.

## Stop, restart and back up

```bash
docker --context kiri compose stop qdrant
docker --context kiri compose up -d --wait qdrant
```

The volume survives container restart and ordinary `docker compose down`. `docker compose down -v` removes it; use that only when intentionally deleting server vectors. After server-side changes, old embedded data is a historical copy, not a current backup.

For consistent backup, pause ingestion/maintenance and preserve both Qdrant snapshots (or a stopped-volume backup) and the matching local SQLite/files. Restoring only one side can leave missing vectors or references. The official [installation guide](https://qdrant.tech/documentation/installation/) covers Docker persistence; the [security guide](https://qdrant.tech/documentation/security/) recommends loopback binding for local development.

## Verification

```bash
MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 uv run pytest -q
```

Existing lifecycle tests use isolated embedded databases. Docker integration tests use disposable namespaces and cover isolation, moved-catalog namespace preservation, rerunnable migration, preserved history/IDs, rollback and deactivation. Without the test URL, the two Docker integration tests are explicitly skipped.

The Docker-enabled run passed **54 tests**. Both phase notebooks also completed in fresh kernels against the server (9 and 20 code cells). The optional photo demonstration remained disabled. All **624 migrated vector values and payloads** were compared with the retained embedded copies, using floating-point tolerance for vector normalization: [vector check](reports/qdrant-docker-vector-check.json). A container restart retained all 624 points and each library remained searchable: [restart check](reports/qdrant-docker-restart-check.json).
