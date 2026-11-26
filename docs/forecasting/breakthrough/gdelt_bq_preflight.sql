-- GDELT BigQuery preflight (owner-run, optional; NOT run by the assistant: no Google access is authorised on this Mac).
-- BigQuery sandbox: no card / no billing account; 1 TiB processed per month; 10 GiB storage; tables expire after 60 days.
-- Rules: public columns only; partition-pruned; never SELECT *; no private data, labels or journals are uploaded. ALWAYS dry-run first:
--   bq query --dry_run --use_legacy_sql=false "$(sed -n '/^-- Q1/,/^-- END Q1/p' gdelt_bq_preflight.sql)"
-- Planning estimate from the 127 sampled files: DATE+DocumentIdentifier+SourceCommonName+V2Organizations+V2Tone ~ 0.06 GB/day, ~20 GB/year,
-- ~0.16 TB for 2019-2026 (Extras/titles add ~26 GB/year). Compare with the dry-run figure before running anything.

-- Q0 schema (metadata only)
SELECT column_name, data_type
FROM `gdelt-bq.gdeltv2.INFORMATION_SCHEMA.COLUMNS`
WHERE table_name = 'gkg_partitioned';
-- END Q0

-- Q1 one sampled day, five columns, small public alias seed, row cap
SELECT DATE, DocumentIdentifier, SourceCommonName, V2Organizations, V2Tone
FROM `gdelt-bq.gdeltv2.gkg_partitioned`
WHERE _PARTITIONTIME >= TIMESTAMP('2024-03-13') AND _PARTITIONTIME < TIMESTAMP('2024-03-14')
  AND REGEXP_CONTAINS(LOWER(V2Organizations), r'(infosys|tata steel|reliance industries|axis bank|wipro)')
LIMIT 2000;
-- END Q1
