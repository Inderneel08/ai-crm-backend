from django.db import migrations


def populate_recipient(apps, schema_editor):
    Draft = apps.get_model('crm', 'EmailDraft')
    for draft in Draft.objects.select_related('contact').filter(recipient='').iterator():
        draft.recipient = draft.contact.email
        draft.save(update_fields=['recipient'])


class Migration(migrations.Migration):
    dependencies = [('crm', '0002_emaildraft_recipient')]
    operations = [migrations.RunPython(populate_recipient, migrations.RunPython.noop)]
