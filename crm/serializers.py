from rest_framework import serializers
from .models import Activity, Contact, EmailDraft, KnowledgeDocument, Lead, Ticket, WorkflowRun


class OwnedSerializer(serializers.ModelSerializer):
    def validate(self, attrs):
        contact = attrs.get('contact')
        if contact and contact.owner_id != self.context['request'].user.id:
            raise serializers.ValidationError({'contact': 'Contact not found.'})
        return attrs


class ContactSerializer(OwnedSerializer):
    class Meta:
        model = Contact
        fields = ['id', 'name', 'email', 'company', 'hubspot_id', 'created_at', 'updated_at']
        read_only_fields = ['id', 'hubspot_id', 'created_at', 'updated_at']

    def validate_email(self, value):
        value = value.strip().lower()
        qs = Contact.objects.filter(owner=self.context['request'].user, email=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('A contact with this email already exists.')
        return value


class LeadSerializer(OwnedSerializer):
    class Meta:
        model = Lead
        fields = ['id', 'contact', 'inquiry', 'status', 'score', 'qualification', 'created_at', 'updated_at']
        read_only_fields = ['id', 'score', 'qualification', 'created_at', 'updated_at']


class TicketSerializer(OwnedSerializer):
    class Meta:
        model = Ticket
        fields = ['id', 'contact', 'subject', 'description', 'status', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']


class WorkflowSerializer(serializers.ModelSerializer):
    draft_id = serializers.UUIDField(source='draft.id', read_only=True, default=None)

    class Meta:
        model = WorkflowRun
        fields = ['id', 'lead', 'status', 'error', 'draft_id', 'idempotency_key', 'created_at', 'updated_at']
        read_only_fields = fields


class DraftSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailDraft
        fields = ['id', 'contact', 'workflow', 'recipient', 'subject', 'body', 'status', 'approved_at', 'sent_at', 'error', 'created_at', 'updated_at']
        read_only_fields = ['id', 'contact', 'workflow', 'recipient', 'status', 'approved_at', 'sent_at', 'error', 'created_at', 'updated_at']

    def validate_subject(self, value):
        if chr(13) in value or chr(10) in value:
            raise serializers.ValidationError('Subject must be a single line.')
        return value


class ActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Activity
        fields = ['id', 'kind', 'entity_id', 'details', 'input_tokens', 'output_tokens', 'duration_ms', 'created_at']
        read_only_fields = fields


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeDocument
        fields = ['id', 'title', 'content', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']
        extra_kwargs = {'content': {'max_length': 30000}}


class InquirySerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField()
    company = serializers.CharField(max_length=200, required=False, default='', allow_blank=True)
    inquiry = serializers.CharField(max_length=10000)

    def validate_email(self, value):
        return value.strip().lower()
