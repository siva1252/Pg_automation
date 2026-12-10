from django.db import migrations

OPTION_TEMPLATES = ["rent_reminder", "rent_followup", "promise_reminder", "promise_followup"]


def forwards(apps, schema_editor):
    """Add option 3 ("Send a Message") to templates still exactly as shipped; edited ones are left alone."""
    from apps.reminders.defaults import (OLD_INVALID_RESPONSE, OLD_PAYMENT_OPTIONS, PAYMENT_OPTIONS,
                                         TEMPLATES)

    MessageTemplate = apps.get_model("reminders", "MessageTemplate")
    for tpl in MessageTemplate.objects.filter(key__in=OPTION_TEMPLATES):
        if tpl.options == OLD_PAYMENT_OPTIONS:
            tpl.options = PAYMENT_OPTIONS
            tpl.save(update_fields=["options"])
    new_invalid = next(body for key, _, body, _ in TEMPLATES if key == "invalid_response")
    MessageTemplate.objects.filter(key="invalid_response", body=OLD_INVALID_RESPONSE).update(body=new_invalid)


class Migration(migrations.Migration):
    dependencies = [("reminders", "0004_new_reply_templates")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
