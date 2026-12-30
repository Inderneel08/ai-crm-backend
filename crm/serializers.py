from rest_framework import serializers
from .models import Activity, Contact, EmailDraft, KnowledgeDocument, Lead, Ticket, UserProfile, WorkflowRun
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.timezone import now

User = get_user_model()

class RegistrationSerializer(serializers.ModelSerializer):

    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(
        write_only=True,
        min_length=8
    )
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)

    class Meta:
        model = User
        fields = [
            'username',
            'email',
            'password',
            'first_name',
            'last_name'
        ]


    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError(
                "Username already exists."
            )
        return value

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "Email already exists."
            )
        return value

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.messages)

        return value

    @transaction.atomic
    def create(self, validated_data):
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            password=validated_data['password'],
            first_name=validated_data['first_name'],
            last_name=validated_data['last_name'],
            is_superuser=False,
            is_staff=False,
            is_active=True,
            date_joined=now(),
        )

        return user
    

class UserProfileCreateSerializer(serializers.ModelSerializer):

    company = serializers.CharField(max_length=200)
    job_title = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=30)

    class Meta:
        model = UserProfile
        fields = ['company', 'job_title', 'phone']


class UserProfileSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.EmailField(source='user.email', read_only=True)
    first_name = serializers.CharField(source='user.first_name', max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(source='user.last_name', max_length=150, required=False, allow_blank=True)

    class Meta:
        model = UserProfile
        fields = ['username', 'email', 'first_name', 'last_name', 'company', 'job_title', 'phone']

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = validated_data.pop('user', {})
        if user_data:
            for field, value in user_data.items():
                setattr(instance.user, field, value)
            instance.user.save(update_fields=list(user_data))
        return super().update(instance, validated_data)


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
