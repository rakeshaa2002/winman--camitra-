"""An entry of the books, its lines and the audit trail are only ever added to. PostgreSQL itself refuses the rest.
The one way out is the removal of a demo client: it names its book in the setting camitra.demo_gone, and a book that is
no demo is refused even then."""
from django.db import migrations

SQL = """
CREATE OR REPLACE FUNCTION ac_demo_goes(the_book bigint) RETURNS boolean AS $$
    SELECT coalesce(current_setting('camitra.demo_gone', true), '') = the_book::text
           AND EXISTS (SELECT 1 FROM accounting_book WHERE id = the_book AND demo <> '');
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION ac_stays() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND ac_demo_goes(OLD.book_id) THEN RETURN OLD; END IF;
    RAISE EXCEPTION 'accounting: % in % refused, what is posted stays', TG_OP, TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ac_entry_stays() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF ac_demo_goes(OLD.book_id) THEN RETURN OLD; END IF;
        RAISE EXCEPTION 'accounting: an entry is never deleted';
    END IF;
    IF (NEW.book_id, NEW.document_id, NEW.part, NEW.version, NEW.date, NEW.kind, NEW.type, NEW.voucher, NEW.number, NEW.ref, NEW.text, NEW.turns_id, NEW.made_at, NEW.made_by_id)
       IS DISTINCT FROM (OLD.book_id, OLD.document_id, OLD.part, OLD.version, OLD.date, OLD.kind, OLD.type, OLD.voucher, OLD.number, OLD.ref, OLD.text, OLD.turns_id, OLD.made_at, OLD.made_by_id)
       OR (NEW.live AND NOT OLD.live) THEN
        RAISE EXCEPTION 'accounting: an entry is never changed, it is turned back';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER ac_entry_line_stays BEFORE UPDATE OR DELETE ON accounting_entryline FOR EACH ROW EXECUTE FUNCTION ac_stays();
CREATE TRIGGER ac_event_stays BEFORE UPDATE OR DELETE ON accounting_bookevent FOR EACH ROW EXECUTE FUNCTION ac_stays();
CREATE TRIGGER ac_entry_stays BEFORE UPDATE OR DELETE ON accounting_entry FOR EACH ROW EXECUTE FUNCTION ac_entry_stays();
"""
REVERSE = """
DROP TRIGGER IF EXISTS ac_entry_stays ON accounting_entry;
DROP TRIGGER IF EXISTS ac_event_stays ON accounting_bookevent;
DROP TRIGGER IF EXISTS ac_entry_line_stays ON accounting_entryline;
DROP FUNCTION IF EXISTS ac_entry_stays();
DROP FUNCTION IF EXISTS ac_stays();
DROP FUNCTION IF EXISTS ac_demo_goes(bigint);
"""


class Migration(migrations.Migration):
    dependencies = [("accounting", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
