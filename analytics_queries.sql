-- ============================================================================
-- EDGELINE 2027 REAL-TIME ORGANIZER DASHBOARD QUERIES (Power BI / Metabase)
-- ============================================================================

-- 1. Unresolved Ground Escalations Queue (Live Ops Triage)
SELECT
    log_id AS ticket_id,
    escalation_urgency AS urgency,
    escalation_status AS status,
    user_identifier AS visitor_phone,
    escalation_notes AS issue_summary,
    created_at AT TIME ZONE 'Asia/Kolkata' AS reported_ist,
    ROUND(EXTRACT(EPOCH FROM (NOW() - created_at)) / 60.0, 1) AS minutes_open
FROM chat_analytics_logs
WHERE is_escalated = TRUE
  AND escalation_status IN ('OPEN', 'ACKNOWLEDGED')
ORDER BY
    CASE escalation_urgency
        WHEN 'CRITICAL' THEN 1
        WHEN 'HIGH' THEN 2
        WHEN 'MEDIUM' THEN 3
        ELSE 4
    END,
    created_at ASC;

-- 2. Top-Searched Exhibitors & Stalls (Floor Traffic Heatmap)
SELECT
    e.company_name,
    e.stall_number,
    e.hall_zone,
    e.category,
    COUNT(l.log_id) AS search_mentions
FROM chat_analytics_logs l
JOIN exhibitors e
    ON l.user_query ILIKE '%' || e.company_name || '%'
    OR l.bot_response ILIKE '%' || e.stall_number || '%'
WHERE l.intent_category = 'stall_lookup'
  AND l.created_at >= '2027-01-26 00:00:00+05:30'
GROUP BY e.company_name, e.stall_number, e.hall_zone, e.category
ORDER BY search_mentions DESC
LIMIT 15;

-- 3. Peak Query Hours & Channel Load (WhatsApp vs. Web)
SELECT
    DATE_TRUNC('hour', created_at AT TIME ZONE 'Asia/Kolkata') AS hour_ist,
    channel,
    COUNT(*) AS total_queries,
    COUNT(DISTINCT user_identifier) AS unique_users,
    ROUND(AVG(latency_ms)) AS avg_latency_ms,
    PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms)::INT AS p95_latency_ms
FROM chat_analytics_logs
GROUP BY 1, 2
ORDER BY hour_ist DESC, channel;

-- 4. Live Visitor Pain Points & Friction Topics
SELECT
    CASE
        WHEN user_query ~* '(park|parking|gate|traffic|bus|metro|shuttle)' THEN 'Parking & Transit'
        WHEN user_query ~* '(pass|qr|ticket|register|entry|badge)' THEN 'Pass & Gate Entry'
        WHEN user_query ~* '(food|lunch|water|washroom|toilet|restroom)' THEN 'Food & Amenities'
        WHEN user_query ~* '(wifi|wi-fi|internet|network|signal)' THEN 'Connectivity / Wi-Fi'
        WHEN user_query ~* '(kart|race|track|paddock|pit)' THEN 'Go-Kart Championship'
        ELSE 'Other Venue Queries'
    END AS friction_topic,
    COUNT(*) AS query_count,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS share_pct,
    SUM(CASE WHEN is_escalated THEN 1 ELSE 0 END) AS escalated_count
FROM chat_analytics_logs
WHERE intent_category IN ('venue_faq', 'pass_status', 'escalation')
GROUP BY 1
ORDER BY query_count DESC;

-- 5. Knowledge Base Blind-Spot Detector (Zero-Hit Queries)
SELECT
    user_query,
    channel,
    intent_category,
    created_at AT TIME ZONE 'Asia/Kolkata' AS asked_at_ist
FROM chat_analytics_logs
WHERE bot_response ~* '(not yet published|no matching|could not find|no exhibitors found|no scheduled sessions)'
ORDER BY created_at DESC
LIMIT 25;
