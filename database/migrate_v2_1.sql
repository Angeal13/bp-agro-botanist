-- ============================================================
-- BP Agro — Migration v2.1
-- Fix 5: Add zone_from / zone_to to botanist_interventions
--
-- Run this ONLY on existing deployments that already have the
-- botanist_interventions table from schema v2.0.
-- New deployments: skip this file — aws_schema.sql already
-- includes these columns.
--
-- Safe to run multiple times (IF NOT EXISTS guards).
-- ============================================================

USE soilmonitornig;

-- Add zone_from column (nullable — NULL for single-zone entries)
ALTER TABLE botanist_interventions
    ADD COLUMN IF NOT EXISTS zone_from VARCHAR(10) NULL
    AFTER zone_code;

-- Add zone_to column
ALTER TABLE botanist_interventions
    ADD COLUMN IF NOT EXISTS zone_to VARCHAR(10) NULL
    AFTER zone_from;

-- Add index for range queries
ALTER TABLE botanist_interventions
    ADD INDEX IF NOT EXISTS idx_farm_range (farm_id, zone_from, zone_to);

-- Verify
SELECT
    COLUMN_NAME,
    COLUMN_TYPE,
    IS_NULLABLE,
    COLUMN_DEFAULT
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = 'soilmonitornig'
  AND TABLE_NAME   = 'botanist_interventions'
  AND COLUMN_NAME  IN ('zone_code','zone_from','zone_to')
ORDER BY ORDINAL_POSITION;
