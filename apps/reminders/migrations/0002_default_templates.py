from django.db import migrations


def forwards(apps, schema_editor):
    from apps.reminders.defaults import load_defaults

    load_defaults(apps.get_model("reminders", "MessageTemplate"), apps.get_model("reminders", "ReminderStep"),
                  apps.get_model("reminders", "AutomationSettings"))


class Migration(migrations.Migration):
    dependencies = [("reminders", "0001_initial")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
