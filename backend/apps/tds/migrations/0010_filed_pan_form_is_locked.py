from django.db import migrations

# The same rule as for a return (0002): a filed form by PAN cannot be changed by any route, also not around save(). Where it stands may be written.
SQL = """
CREATE OR REPLACE FUNCTION tds_parts_of_a_filed_pan_form() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT 1 FROM tds_panform WHERE id = OLD.form_id AND locked) THEN
        RAISE EXCEPTION 'tds: the form is filed, % refused', TG_OP;
    END IF;
    IF TG_OP <> 'DELETE' AND EXISTS (SELECT 1 FROM tds_panform WHERE id = NEW.form_id AND locked) THEN
        RAISE EXCEPTION 'tds: the form is filed, % refused', TG_OP;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER tds_pan_row_locked BEFORE INSERT OR UPDATE OR DELETE ON tds_panformrow
    FOR EACH ROW EXECUTE FUNCTION tds_parts_of_a_filed_pan_form();
CREATE TRIGGER tds_pan_buyer_locked BEFORE INSERT OR UPDATE OR DELETE ON tds_panformbuyer
    FOR EACH ROW EXECUTE FUNCTION tds_parts_of_a_filed_pan_form();

CREATE OR REPLACE FUNCTION tds_filed_pan_form() RETURNS trigger AS $$
BEGIN
    IF NOT OLD.locked THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    IF TG_OP = 'DELETE' OR NOT NEW.locked
       OR (NEW.client_id, NEW.purpose, NEW.law, NEW.fy, NEW.day, NEW.month, NEW.share, NEW.data, NEW.previous_id, NEW.pay_on)
          IS DISTINCT FROM (OLD.client_id, OLD.purpose, OLD.law, OLD.fy, OLD.day, OLD.month, OLD.share, OLD.data, OLD.previous_id, OLD.pay_on) THEN
        RAISE EXCEPTION 'tds: the form is filed, % refused', TG_OP;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER tds_pan_form_locked BEFORE UPDATE OR DELETE ON tds_panform
    FOR EACH ROW EXECUTE FUNCTION tds_filed_pan_form();
"""
REVERSE = """
DROP TRIGGER IF EXISTS tds_pan_form_locked ON tds_panform;
DROP TRIGGER IF EXISTS tds_pan_row_locked ON tds_panformrow;
DROP TRIGGER IF EXISTS tds_pan_buyer_locked ON tds_panformbuyer;
DROP FUNCTION IF EXISTS tds_filed_pan_form();
DROP FUNCTION IF EXISTS tds_parts_of_a_filed_pan_form();
"""


class Migration(migrations.Migration):
    dependencies = [("tds", "0009_by_pan")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
