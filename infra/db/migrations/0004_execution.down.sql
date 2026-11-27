DROP FUNCTION IF EXISTS wf_claim(text, int), wf_heartbeat(uuid, text, int), wf_due_schedules(), wf_tenants();
DROP TABLE IF EXISTS trace_spans, schedules, workflow_definitions, artifacts, tool_health, tool_settings, webhook_events,
  oauth_states, integrations, vault_secrets, connector_mock_objects, side_effect_ledger, workflow_signals,
  workflow_activities, workflow_runs CASCADE;
