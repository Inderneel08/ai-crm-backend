import logging
from celery import shared_task
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from . import agents
from .models import EmailDraft, Lead, WorkflowRun

logger = logging.getLogger(__name__)


@shared_task
def run_inquiry(run_id):
    claimed = WorkflowRun.objects.filter(id=run_id, status=WorkflowRun.Status.QUEUED).update(
        status=WorkflowRun.Status.RUNNING, error='')
    if not claimed:
        return
    run = WorkflowRun.objects.select_related('lead__contact').get(id=run_id)
    try:
        qualification = agents.qualify(run.lead)
        message = agents.draft_email(run.owner_id, run.lead.contact,
            {'inquiry': run.lead.inquiry, 'qualification': qualification.model_dump()}, run.id)
        with transaction.atomic():
            lead = run.lead
            lead.score = qualification.score
            lead.qualification = qualification.model_dump()
            lead.status = Lead.Status.QUALIFIED if qualification.score >= 60 else Lead.Status.NEW
            lead.save()
            EmailDraft.objects.create(owner_id=run.owner_id, contact=lead.contact, recipient=lead.contact.email, workflow=run,
                subject=message.subject.replace('\r', ' ').replace('\n', ' ')[:250], body=message.body)
            run.status = WorkflowRun.Status.COMPLETED
            run.save(update_fields=['status', 'updated_at'])
            agents.audit(run.owner_id, 'workflow.completed', run.id)
    except Exception as exc:
        logger.exception('Inquiry workflow failed: %s', run_id)
        WorkflowRun.objects.filter(id=run_id).update(status=WorkflowRun.Status.FAILED,
            error='Workflow failed (' + type(exc).__name__ + ').')
        agents.audit(run.owner_id, 'workflow.failed', run.id, {'error_type': type(exc).__name__})


@shared_task
def deliver_draft(draft_id):
    claimed = EmailDraft.objects.filter(id=draft_id, status=EmailDraft.Status.APPROVED).update(
        status=EmailDraft.Status.SENDING, error='')
    if not claimed:
        return
    draft = EmailDraft.objects.select_related('contact').get(id=draft_id)
    try:
        send_mail(draft.subject, draft.body, None, [draft.recipient], fail_silently=False)
    except Exception as exc:
        logger.exception('Email delivery failed: %s', draft_id)
        EmailDraft.objects.filter(id=draft_id).update(status=EmailDraft.Status.FAILED,
            error='Delivery failed or is uncertain (' + type(exc).__name__ + '). Verify before retrying.')
        agents.audit(draft.owner_id, 'email.failed', draft.id, {'error_type': type(exc).__name__})
        return
    EmailDraft.objects.filter(id=draft_id).update(status=EmailDraft.Status.SENT, sent_at=timezone.now())
    agents.audit(draft.owner_id, 'email.sent', draft.id)
