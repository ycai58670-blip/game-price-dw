-- 2. 联合主键唯一性检查 (snapshot_date, deal_id)
SELECT
    'dwd_pk_unique' AS check_name,
    'ERROR' AS severity,
    COUNT(*) AS failed_rows
FROM (
    SELECT snapshot_date, run_id, deal_id
    FROM dwd_deal_daily_snapshot
    GROUP BY snapshot_date, run_id, deal_id
    HAVING COUNT(*) > 1
);
