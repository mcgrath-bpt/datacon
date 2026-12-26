# Authenticated local catalogue

Use the development checkout with Docker Compose and OpenSSL on the host. The [service inventory](V1_SERVICES.md) lists the five services. This profile is for the public synthetic Opharma fixture. It has no host ports, browser UI, Airflow scheduler or shared tenancy. The Tech Lead decision on [DEP-002](DEPENDENCIES.md#dep-002) is pending.

## Start and publish

Choose one route. To produce fresh evidence and publish it, run `./datacon pipeline example-all --catalogue` with an unused name. To start all five services without producing data, run `./datacon --instance example-full up --full`. Core startup alone remains `up`.

For an existing [pipeline instance](LOCAL_PIPELINE.md), run the following commands. Publication starts the catalogue if needed.

```sh
./datacon --instance example-all catalogue up
./datacon --instance example-all catalogue publish
cat .local/instances/example-all/publication.json
./datacon --instance example-all catalogue backup
./datacon --instance example-all catalogue down
./datacon --instance example-all down
```

The private Compose project `dcmeta-<instance>` starts the database and search engine, waits for migration to exit successfully and then starts the API. The server uses basic login and JWT authorisation with registration disabled. The finite publisher checks that anonymous table reads fail before signing in as the instance administrator. It verifies the pinned server and SDK versions. Only the publisher and server group use the generated login. Keep the internal network isolated. Traffic within it uses HTTP and the internal search engine has no authentication.

The publisher receives saved results over stdin. It has no warehouse credentials or checkout mounts. Its four Python modules are mounted read-only. A separate administrative identity would be needed for shared use.

## Persistence and recovery

Both down commands preserve named volumes. Keep the matching private instance directory under `.local/instances` with its database password, signing keys, administrator login and encryption key. Do not commit, share or rotate these independently. Existing password-only trials must remain separate. Stop them with `catalogue down` and use a fresh instance for authenticated runs. There is no automatic conversion.

The backup command writes a PostgreSQL custom archive into the private instance directory. Keep a protected copy off the Docker host with the corresponding keys. The archive contains sensitive catalogue data. It excludes the warehouse, project files and Elasticsearch index. For a database recovery rehearsal, set `archive` to the printed archive path. Use a new database name each time.

```sh
docker exec dcmeta-example-all-metadata-db-1 createdb -U catalogue restoration_test
docker exec -i dcmeta-example-all-metadata-db-1 pg_restore --exit-on-error -U catalogue -d restoration_test < "$archive"
docker exec dcmeta-example-all-metadata-db-1 psql -U catalogue -d restoration_test -c 'SELECT count(*) FROM table_entity'
```

This checks the database copy. A full disaster recovery procedure must also restore the matching keys and rebuild search indexes before switching clients. Live cutover and search reconstruction have no acceptance evidence. For a clean reset, use a fresh instance name and retain the old one until recovery is verified. Project database reset has no access to catalogue volumes.

## Publication rules

- Git supplies project-qualified physical names, types, the proposed owner team, glossary terms, synthetic classification and contract links. The publisher creates missing assets and adds absent owners and tags. It preserves existing descriptions, column annotations and additional owners. Schema drift stops publication. Review changed contract links on existing assets against the authoritative links in the receipt.
- The mapping covers 11 public input tables, three SQLite intermediates, five warehouse targets and a logical validation table. S2 and S4 use direct public inputs in PostgreSQL. S1, S3 and S5 pass through SQLite. Edges describe declared dependencies with run and snapshot provenance. They do not assert column-level tracing. See `publication.json` under `unmapped` for excluded objects and unsupported fields. The original ODCS files remain authoritative.
- `pipeline.json` exists before sync. Each of 51 GX observations, six scoped rates and the overall run has a stable case name. The result stores the original timestamp, revision, snapshot where applicable, observed values, parameters and severity. PASS maps to Success. ALERT and FAIL map to Failed with warning and error severity respectively. ERROR and NO_DATA map to Aborted with distinct original outcomes. No rule is scheduled in OpenMetadata.
- Failed runs with a saved timestamp can be published explicitly. Only validation evidence is sent. No new warehouse asset is claimed. A failure before a report exists has no publishable result. Older reports without the new mapping retain the legacy asset-only path on fresh catalogues.
- API writes are incremental. After a failure, repeat `catalogue publish` using the unchanged evidence. The publisher checks each case at the original millisecond, rejects conflicting history and checks identifiers on repeat runs. Avoid concurrent writers for the same receipt. A successful sync describes transport and verification. Read the original outcome for quality.

## Optional remote publication

Use only a compatible, authorised OpenMetadata 2.0.5 service. Set `DATACON_CATALOGUE_URL` to its HTTPS origin without a path or embedded credentials. Provision a read-only bearer token file at `.local/instances/<instance>/remote_token` through your secret manager, readable by the ingestion container inside the protected directory. Run `./datacon --instance <instance> catalogue remote` only when authorised to send that instance's synthetic metadata. This explicit command uses a separate network and mounts only the remote token and publisher code. It verifies TLS, refuses redirects and records `remote-publication.json` separately. The token must permit the required catalogue reads and writes. A live remote endpoint has not been qualified.

See the [acceptance record](evidence/2026-12-26-catalogue.md) for reproduction and resource samples.
