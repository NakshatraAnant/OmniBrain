-- 0006 (expand-only): tenant-filtered claim so isolated harness workers (evaluation tenant) never pick up another
-- tenant's runs. The 2-argument wf_claim from 0004 is kept unchanged for backward compatibility.
CREATE OR REPLACE FUNCTION wf_claim(p_worker text, p_lease_s int, p_tenant uuid)
RETURNS TABLE (run_id uuid, tenant_id uuid, company_id uuid, workflow text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  RETURN QUERY
  WITH c AS (
    SELECT r.id FROM workflow_runs r
    WHERE (p_tenant IS NULL OR r.tenant_id = p_tenant) AND (
          (r.status IN ('pending','waiting') AND r.next_run_at <= now())
       OR (r.status = 'running' AND r.lease_expires_at < now()))
    ORDER BY r.next_run_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
  UPDATE workflow_runs w SET status = 'running', lease_owner = p_worker,
         lease_expires_at = now() + make_interval(secs => p_lease_s), attempts = w.attempts + 1, updated_at = now()
  FROM c WHERE w.id = c.id
  RETURNING w.id, w.tenant_id, w.company_id, w.workflow;
END $$;
GRANT EXECUTE ON FUNCTION wf_claim(text, int, uuid) TO omnibrain_app;
