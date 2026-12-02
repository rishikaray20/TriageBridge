# 0004. OpenSearch as the SIEM data store instead of a Wazuh manager

Date: 2026-12-02. Status: accepted.

## Context

Agents need a SIEM to query telemetry. The options are a full Wazuh stack (manager, indexer,
dashboard) that replays the logs, or a plain OpenSearch node fed by our own ingestion.

## Decision

Run a single-node OpenSearch 3.10.0, with OpenSearch Dashboards 3.10.0 in an optional compose
profile. Reasons, each with its source in `docs/notes/opensearch.md`:

1. AIT-ADS already ships the Wazuh and Suricata alerts produced by replaying the logs through
   Wazuh, so re-running a Wazuh manager adds nothing to the alert set. The dataset authors'
   README says the replay takes as long as the simulation: 4-6 days per scenario.
2. Memory: this laptop gives Docker 3.9 GB. A single OpenSearch node runs with a 1 GB heap,
   while Wazuh documents higher minimums for its central components.
3. The Wazuh indexer is built on OpenSearch, so queries written against our indices carry
   over to a real Wazuh deployment.

`docker-compose.yml` has a `wazuh` profile placeholder for a future adapter. The security
plugin is disabled for local development only; the compose file and README mark this as
dev-only.

## Consequences

We own the index templates and the ingestion. Wazuh's decoders are not applied to telemetry;
our parsers normalise to ECS-style fields instead.
