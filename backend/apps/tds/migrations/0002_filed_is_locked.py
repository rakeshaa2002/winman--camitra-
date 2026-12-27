from django.db import migrations

# A filed return cannot be changed by any route, also not around save(): its rows not at all, the return itself only in where it stands.
SQL = """
CREATE OR REPLACE FUNCTION tds_rows_of_a_filed_return() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT 1 FROM tds_tdsreturn WHERE id = OLD.ret_id AND locked) THEN
        RAISE EXCEPTION 'tds: the return is filed, % refused', TG_OP;
    END IF;
    IF TG_OP <> 'DELETE' AND EXISTS (SELECT 1 FROM tds_tdsreturn WHERE id = NEW.ret_id AND locked) THEN
        RAISE EXCEPTION 'tds: the return is filed, % refused', TG_OP;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER tds_deduction_locked BEFORE INSERT OR UPDATE OR DELETE ON tds_tdsdeduction
    FOR EACH ROW EXECUTE FUNCTION tds_rows_of_a_filed_return();

CREATE OR REPLACE FUNCTION tds_filed_return() RETURNS trigger AS $$
BEGIN
    IF NOT OLD.locked THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    IF TG_OP = 'DELETE' OR NOT NEW.locked
       OR (NEW.tan_id, NEW.purpose, NEW.fy, NEW.quarter, NEW.law, NEW.number, NEW.kind, NEW.answers, NEW.nil_reason, NEW.as_filed)
          IS DISTINCT FROM (OLD.tan_id, OLD.purpose, OLD.fy, OLD.quarter, OLD.law, OLD.number, OLD.kind, OLD.answers, OLD.nil_reason, OLD.as_filed) THEN
        RAISE EXCEPTION 'tds: the return is filed, % refused', TG_OP;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER tds_return_locked BEFORE UPDATE OR DELETE ON tds_tdsreturn
    FOR EACH ROW EXECUTE FUNCTION tds_filed_return();
"""
REVERSE = """
DROP TRIGGER IF EXISTS tds_return_locked ON tds_tdsreturn;
DROP TRIGGER IF EXISTS tds_deduction_locked ON tds_tdsdeduction;
DROP FUNCTION IF EXISTS tds_filed_return();
DROP FUNCTION IF EXISTS tds_rows_of_a_filed_return();
"""


class Migration(migrations.Migration):
    dependencies = [("tds", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
