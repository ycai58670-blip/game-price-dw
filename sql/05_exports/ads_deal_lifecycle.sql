SELECT *
FROM ads_deal_lifecycle
ORDER BY first_missing_at DESC NULLS LAST, lifecycle_status, game_title, store_id, game_id, observed_episode_id;
