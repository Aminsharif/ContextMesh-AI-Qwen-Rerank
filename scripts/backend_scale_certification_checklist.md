# Backend Scale Certification Checklist

Version: `2026.04`

## Common Criteria

- [ ] Filter pushdown correctness validated for `tenant_id`, `document_version_id`, and ACL tags.
- [ ] Benchmark suite `filtered-ann-scale-certification` passes target SLAs at production-scale corpus size.
- [ ] p95 latency stable under concurrent query fanout (`ENTERPRISE_RETRIEVAL_MAX_CONCURRENCY`).
- [ ] Degraded mode rate stays below configured SLO threshold during soak tests.
- [ ] Active revision set/get/rollback semantics validated against shared control-plane table.
- [ ] Health checks and retry behavior verified during induced transient failures.

## pgvector

- [ ] Query plans confirm index usage for ANN and metadata filter predicates.
- [ ] Vacuum/analyze strategy documented and validated under sustained write load.
- [ ] Partitioning and maintenance tasks tested at tenant skew extremes.

## qdrant

- [ ] Payload index coverage validated for all mandatory filter fields.
- [ ] Collection optimizer settings tuned and benchmarked for mixed read/write workloads.

## weaviate

- [ ] Hybrid/vector query configuration documented and performance-tested with filter pushdown.
- [ ] Class schema and property indexing strategy reviewed for high-cardinality tenants.

## pinecone

- [ ] Namespace and metadata filter strategy validated for multi-tenant isolation.
- [ ] Throughput and latency limits validated for target index pod/serverless tier.

## chroma (non-production baseline)

- [ ] Development-only limits documented; not approved for production scale certification.
