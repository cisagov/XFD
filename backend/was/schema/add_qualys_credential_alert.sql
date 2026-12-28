-- Apply once to existing WAS databases before deploying credential alerts.
-- New installations already include these columns in the creation script.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE was_batch_runs
    ADD COLUMN credential_alert_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (credential_alert_status IN ('pending', 'sending', 'sent', 'held')),
    ADD COLUMN credential_alert_message_id TEXT;
ALTER TABLE was_test_replay_batches
    ADD COLUMN credential_alert_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (credential_alert_status IN ('pending', 'sending', 'sent', 'held')),
    ADD COLUMN credential_alert_message_id TEXT;
COMMIT;
