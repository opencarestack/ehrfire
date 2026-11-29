from django.db import migrations


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("""
        CREATE FUNCTION ehrfire_security_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Session termination evidence is append-only'; END; $$;
        CREATE TRIGGER session_termination_immutable BEFORE UPDATE OR DELETE
        ON ehrfire_security_sessiontermination FOR EACH ROW EXECUTE FUNCTION ehrfire_security_immutable();
    """)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "DROP TRIGGER session_termination_immutable ON ehrfire_security_sessiontermination"
        )
        schema_editor.execute("DROP FUNCTION ehrfire_security_immutable()")


class Migration(migrations.Migration):
    dependencies = [("ehrfire_security", "0001_initial")]
    operations = [migrations.RunPython(forwards, backwards)]
