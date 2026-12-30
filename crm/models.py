import uuid
from django.conf import settings
from django.db import models
from pgvector.django import VectorField


class OwnedModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class UserProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile"
    )
    company = models.CharField(max_length=200, blank=True)
    job_title = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=30, blank=True)



class Contact(OwnedModel):
    name = models.CharField(max_length=200)
    email = models.EmailField()
    company = models.CharField(max_length=200, blank=True)
    hubspot_id = models.CharField(max_length=100, blank=True, editable=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner', 'email'], name='unique_owner_contact_email')]


class Lead(OwnedModel):
    class Status(models.TextChoices):
        NEW = 'new'
        QUALIFIED = 'qualified'
        DISQUALIFIED = 'disqualified'
        WON = 'won'
        LOST = 'lost'

    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name='leads')
    inquiry = models.TextField()
    status = models.CharField(max_length=20, choices=Status, default=Status.NEW)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    qualification = models.JSONField(default=dict, blank=True)


class Ticket(OwnedModel):
    class Status(models.TextChoices):
        OPEN = 'open'
        IN_PROGRESS = 'in_progress'
        RESOLVED = 'resolved'

    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name='tickets')
    subject = models.CharField(max_length=250)
    description = models.TextField()
    status = models.CharField(max_length=20, choices=Status, default=Status.OPEN)


class WorkflowRun(OwnedModel):
    class Status(models.TextChoices):
        QUEUED = 'queued'
        RUNNING = 'running'
        COMPLETED = 'completed'
        FAILED = 'failed'

    lead = models.OneToOneField(Lead, on_delete=models.CASCADE, related_name='workflow')
    idempotency_key = models.CharField(max_length=200)
    request_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=20, choices=Status, default=Status.QUEUED)
    error = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner', 'idempotency_key'], name='unique_owner_workflow_key')]


class EmailDraft(OwnedModel):
    class Status(models.TextChoices):
        PENDING = 'pending'
        APPROVED = 'approved'
        SENDING = 'sending'
        SENT = 'sent'
        FAILED = 'failed'

    contact = models.ForeignKey(Contact, on_delete=models.CASCADE, related_name='email_drafts')
    workflow = models.OneToOneField(WorkflowRun, null=True, blank=True, on_delete=models.CASCADE, related_name='draft')
    recipient = models.EmailField(default='')
    subject = models.CharField(max_length=250)
    body = models.TextField()
    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING)
    approved_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)


class Activity(OwnedModel):
    kind = models.CharField(max_length=80)
    entity_id = models.UUIDField(null=True, blank=True)
    details = models.JSONField(default=dict)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    duration_ms = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']


class KnowledgeDocument(OwnedModel):
    title = models.CharField(max_length=250)
    content = models.TextField()


class KnowledgeChunk(OwnedModel):
    document = models.ForeignKey(KnowledgeDocument, on_delete=models.CASCADE, related_name='chunks')
    position = models.PositiveIntegerField()
    content = models.TextField()
    embedding = VectorField(dimensions=1536, null=True)
    embedding_model = models.CharField(max_length=100)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['document', 'position'], name='unique_document_chunk_position')]
