SELECT
    'dwd_run_manifest_valid' AS check_name,
    'WARN' AS severity,
    COUNT(*) AS failed_rows
FROM dwd_run_manifest
WHERE manifest_status <> 'VALID'
   OR request_success = FALSE
   OR pages_fetched < total_pages_reported + 1
   OR query_on_sale = FALSE
   OR query_sort_by <> 'DealRating'
   OR total_pages_header_present = FALSE
   OR row_count = 0
   OR stores_request_success = FALSE
   OR unknown_deal_store_count > 0;
