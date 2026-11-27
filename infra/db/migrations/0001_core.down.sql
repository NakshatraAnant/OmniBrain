-- Guarded down-migration for 0001_core. Refuses to run if audit events exist unless the
-- operator explicitly sets omnibrain.allow_destructive_down = 'on' (audit data is never dropped silently).
DO $$ BEGIN
  IF coalesce(current_setting('omnibrain.allow_destructive_down', true), '') <> 'on'
     AND EXISTS (SELECT 1 FROM audit_events LIMIT 1) THEN
    RAISE EXCEPTION 'refusing to drop audit_events containing data; set omnibrain.allow_destructive_down=on';
  END IF;
END $$;
DROP TABLE IF EXISTS audit_events CASCADE;
DROP FUNCTION IF EXISTS audit_append(uuid, text, text, text, text);
DROP FUNCTION IF EXISTS audit_block_mutation();
DROP FUNCTION IF EXISTS audit_ts(timestamptz);
DROP FUNCTION IF EXISTS ensure_audit_partition(date);
DROP TABLE IF EXISTS push_subscriptions, notifications, settings, kill_switches, policies, budget_alerts, budgets,
  cost_events, idempotency_keys, task_events, model_calls, tool_calls, approval_decisions, approvals, steps, task_runs,
  tasks, kpi_observations, kpis, goals, projects, enrollment_tokens, sessions, auth_challenges, passkey_credentials,
  invitations, user_company_grants, companies, users, tenants CASCADE;
DROP FUNCTION IF EXISTS auth_user_by_email(text);
DROP FUNCTION IF EXISTS auth_user_by_id(uuid);
DROP FUNCTION IF EXISTS auth_touch_login(uuid);
DROP FUNCTION IF EXISTS app_company_ok(uuid);
DROP FUNCTION IF EXISTS app_user();
DROP FUNCTION IF EXISTS app_tenant();
