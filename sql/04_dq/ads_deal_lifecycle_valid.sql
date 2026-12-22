SELECT
    'ads_deal_lifecycle_valid' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM ads_deal_lifecycle
WHERE lifecycle_status NOT IN ('ACTIVE', 'UNOBSERVED', 'ACTIVE_OFF_CHART', 'NO_ACTIVE_DEAL', 'UNRESOLVED')
   OR (lifecycle_status = 'NO_ACTIVE_DEAL' AND confirmed_end_at IS NULL)
   OR (lifecycle_status = 'ACTIVE_OFF_CHART' AND last_active_at IS NULL);
