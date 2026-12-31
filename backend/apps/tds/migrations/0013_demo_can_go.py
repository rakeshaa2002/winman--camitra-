from django.db import migrations, models

# The demo client can be taken away again with everything in it, its filed return too. A TAN is marked as demo only by the software, when it
# loads its own made-up data; for every other TAN the lock of 0002 stays as it was.
ROWS = """
CREATE OR REPLACE FUNCTION tds_rows_of_a_filed_return() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT 1 FROM tds_tdsreturn WHERE id = OLD.ret_id AND locked) {rows} THEN
        RAISE EXCEPTION 'tds: the return is filed, % refused', TG_OP;
    END IF;
    IF TG_OP <> 'DELETE' AND EXISTS (SELECT 1 FROM tds_tdsreturn WHERE id = NEW.ret_id AND locked) THEN
        RAISE EXCEPTION 'tds: the return is filed, % refused', TG_OP;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION tds_filed_return() RETURNS trigger AS $$
BEGIN
    IF NOT OLD.locked {ret} THEN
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
"""
NOW = ROWS.replace("{rows}", "AND NOT (TG_OP = 'DELETE' AND EXISTS (SELECT 1 FROM tds_tdsreturn r JOIN TANS t ON t.id = r.tan_id WHERE t.demo AND r.id = OLD.ret_id))").replace(
    "{ret}", "OR (TG_OP = 'DELETE' AND EXISTS (SELECT 1 FROM TANS t WHERE t.demo AND t.id = OLD.tan_id))")
BEFORE = ROWS.replace("{rows}", "").replace("{ret}", "")

# the same for a form by PAN that is marked as demo
FORMS = """
CREATE OR REPLACE FUNCTION tds_parts_of_a_filed_pan_form() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT 1 FROM tds_panform WHERE id = OLD.form_id AND locked {rows}) THEN
        RAISE EXCEPTION 'tds: the form is filed, % refused', TG_OP;
    END IF;
    IF TG_OP <> 'DELETE' AND EXISTS (SELECT 1 FROM tds_panform WHERE id = NEW.form_id AND locked) THEN
        RAISE EXCEPTION 'tds: the form is filed, % refused', TG_OP;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION tds_filed_pan_form() RETURNS trigger AS $$
BEGIN
    IF NOT OLD.locked {form} THEN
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
"""
FORMS_NOW = FORMS.replace("{rows}", "AND NOT (TG_OP = 'DELETE' AND demo)").replace("{form}", "OR (TG_OP = 'DELETE' AND OLD.demo)")
FORMS_BEFORE = FORMS.replace(" {rows}", "").replace(" {form}", "")


def write(sql):
    def run(apps, editor):
        editor.execute(sql.replace("TANS", apps.get_model("tds", "TanRegistration")._meta.db_table).replace("tds_tdsreturn", apps.get_model("tds", "TdsReturn")._meta.db_table), params=None)
    return run


class Migration(migrations.Migration):
    dependencies = [("tds", "0012_workspace")]
    operations = [
        migrations.RunPython(write(NOW), write(BEFORE)),
        migrations.RunSQL(FORMS_NOW, FORMS_BEFORE),
        migrations.AlterField("tdschallan", "check_state", models.CharField(
            choices=[("UNCHECKED", "Not checked"), ("MATCHED", "Matched"), ("PARTLY", "Partially matched"), ("NOT_FOUND", "Not found")], default="UNCHECKED", max_length=10)),
    ]
