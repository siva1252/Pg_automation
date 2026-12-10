from django.db import migrations


def forwards(apps, schema_editor):
    """Adds only the templates that don't exist yet; templates an admin edited are left alone."""
    from apps.reminders.defaults import load_defaults

    load_defaults(apps.get_model("reminders", "MessageTemplate"), apps.get_model("reminders", "ReminderStep"),
                  apps.get_model("reminders", "AutomationSettings"))


class Migration(migrations.Migration):
    dependencies = [("reminders", "0003_daily_followup")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
