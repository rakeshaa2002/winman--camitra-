from django.db import migrations

SQL = """
CREATE OR REPLACE FUNCTION gst_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % refused', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER portal_request_attempt_no_change BEFORE UPDATE OR DELETE ON portal_request_attempt
    FOR EACH ROW EXECUTE FUNCTION gst_append_only();
CREATE TRIGGER gst_credential_use_no_delete BEFORE DELETE ON gst_credential_use
    FOR EACH ROW EXECUTE FUNCTION gst_append_only();
-- how a use ended is added once, into a blank outcome; nothing else in the line can change
CREATE TRIGGER gst_credential_use_no_change BEFORE UPDATE ON gst_credential_use
    FOR EACH ROW WHEN (OLD.outcome <> '' OR (OLD.id, OLD.registration_id, OLD.portal, OLD.user_id, OLD.period, OLD.purpose, OLD."timestamp")
        IS DISTINCT FROM (NEW.id, NEW.registration_id, NEW.portal, NEW.user_id, NEW.period, NEW.purpose, NEW."timestamp"))
    EXECUTE FUNCTION gst_append_only();
"""
REVERSE = """
DROP TRIGGER IF EXISTS portal_request_attempt_no_change ON portal_request_attempt;
DROP TRIGGER IF EXISTS gst_credential_use_no_delete ON gst_credential_use;
DROP TRIGGER IF EXISTS gst_credential_use_no_change ON gst_credential_use;
DROP FUNCTION IF EXISTS gst_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [("gst", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
