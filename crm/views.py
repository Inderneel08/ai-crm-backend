import hashlib
import json
import logging
import uuid
from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from . import agents, integrations, tasks
from .models import Activity, Contact, EmailDraft, KnowledgeChunk, KnowledgeDocument, Lead, Ticket, UserProfile, WorkflowRun
from .serializers import (ActivitySerializer, ContactSerializer, DocumentSerializer, DraftSerializer,
    InquirySerializer, LeadSerializer, TicketSerializer, WorkflowSerializer, RegistrationSerializer,
    UserProfileCreateSerializer, UserProfileSerializer)

logger = logging.getLogger(__name__)


@api_view(['GET'])
@permission_classes([AllowAny])
@throttle_classes([])
def health(request):
    from django.db import connection
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        return Response({'status': 'ok'})
    except Exception:
        return Response({'status': 'unavailable'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


def enqueue(task, pk):
    def publish():
        try:
            task.delay(str(pk))
        except Exception:
            logger.exception('Unable to publish %s for %s', task.name, pk)
    transaction.on_commit(publish)


class OwnedViewSet(viewsets.ModelViewSet):
    def get_queryset(self):
        return self.queryset.filter(owner=self.request.user)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class AITrottle(ScopedRateThrottle):
    scope = 'ai'


class UserViewSet(viewsets.ModelViewSet):

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]

        return [IsAuthenticated()]


    def create(self,request):
        logger.info("User registration requested")

        serializer = RegistrationSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        try:
            user = serializer.save()
        except RuntimeError as e:
            logger.exception("Registration failed")
            return Response(
                {"detail": "User creation failed."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        return Response({
            "message": "User created successfully",
            "username": user.username
        }, status=201)

    def create_profile(self, request):
        if UserProfile.objects.filter(user=request.user).exists():
            return Response({'detail': 'User profile already exists.'}, status=status.HTTP_409_CONFLICT)

        serializer = UserProfileCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                profile = serializer.save(user=request.user)
        except IntegrityError:
            if UserProfile.objects.filter(user=request.user).exists():
                return Response({'detail': 'User profile already exists.'}, status=status.HTTP_409_CONFLICT)
            raise
        return Response(UserProfileSerializer(profile).data, status=status.HTTP_201_CREATED)

    def profile(self, request):
        try:
            profile = UserProfile.objects.get(user=request.user)
        except UserProfile.DoesNotExist:
            return Response({'detail': 'User profile not found.'}, status=status.HTTP_404_NOT_FOUND)

        if request.method == 'PATCH':
            serializer = UserProfileSerializer(profile, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
        else:
            serializer = UserProfileSerializer(profile)
        return Response(serializer.data)


class ContactViewSet(OwnedViewSet):
    queryset = Contact.objects.all().order_by('-created_at')
    serializer_class = ContactSerializer

    @action(detail=True, methods=['post'])
    def sync(self, request, pk=None):
        contact = self.get_object()
        if not settings.HUBSPOT_ACCESS_TOKEN:
            return Response({'detail': 'HubSpot is not configured.'}, status=503)
        try:
            remote_id = integrations.sync_contact(contact)
            contact.hubspot_id = remote_id
            contact.save(update_fields=['hubspot_id', 'updated_at'])
            agents.audit(request.user.id, 'hubspot.synced', contact.id)
            return Response(self.get_serializer(contact).data)
        except Exception:
            logger.exception('HubSpot sync failed for %s', contact.id)
            return Response({'detail': 'HubSpot sync failed. Verify remote state before retrying.'}, status=502)


class LeadViewSet(OwnedViewSet):
    queryset = Lead.objects.all().order_by('-created_at')
    serializer_class = LeadSerializer


class TicketViewSet(OwnedViewSet):
    queryset = Ticket.objects.all().order_by('-created_at')
    serializer_class = TicketSerializer

    @action(detail=True, methods=['post'], throttle_classes=[AITrottle])
    def draft_reply(self, request, pk=None):
        ticket = self.get_object()
        try:
            message, sources = agents.support_reply(ticket)
            draft = EmailDraft.objects.create(owner=request.user, contact=ticket.contact, recipient=ticket.contact.email,
                subject=message.subject.replace(chr(13), ' ').replace(chr(10), ' ')[:250], body=message.body)
            agents.audit(request.user.id, 'support.draft', ticket.id, {'draft_id': str(draft.id), 'sources': sources})
            return Response(DraftSerializer(draft).data, status=201)
        except Exception:
            logger.exception('Support draft failed for %s', ticket.id)
            return Response({'detail': 'Unable to generate a support draft.'}, status=502)


class WorkflowViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = WorkflowRun.objects.all().order_by('-created_at')
    serializer_class = WorkflowSerializer

    def get_queryset(self):
        return self.queryset.filter(owner=self.request.user)

    @action(detail=True, methods=['post'], throttle_classes=[AITrottle])
    def retry(self, request, pk=None):
        run = self.get_object()
        with transaction.atomic():
            changed = WorkflowRun.objects.filter(id=run.id, status__in=['failed', 'queued']).update(status='queued', error='')
            if not changed:
                return Response({'detail': 'Only failed or queued workflows can be retried.'}, status=409)
            enqueue(tasks.run_inquiry, run.id)
        run.refresh_from_db()
        return Response(self.get_serializer(run).data)


@api_view(['POST'])
@throttle_classes([AITrottle])
def inquiry(request):
    serializer = InquirySerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    key = request.headers.get('Idempotency-Key') or str(uuid.uuid4())
    if len(key) > 200:
        return Response({'detail': 'Idempotency-Key must be at most 200 characters.'}, status=400)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    def existing_response(run):
        if run.request_hash != digest:
            return Response({'detail': 'Idempotency key was used with a different request.'}, status=409)
        return Response(WorkflowSerializer(run).data, status=200)
    try:
        with transaction.atomic():
            existing = WorkflowRun.objects.filter(owner=request.user, idempotency_key=key).first()
            if existing:
                return existing_response(existing)
            contact, _ = Contact.objects.get_or_create(owner=request.user, email=data['email'],
                defaults={'name': data['name'], 'company': data['company']})
            lead = Lead.objects.create(owner=request.user, contact=contact, inquiry=data['inquiry'])
            run = WorkflowRun.objects.create(owner=request.user, lead=lead, idempotency_key=key, request_hash=digest)
            agents.audit(request.user.id, 'workflow.created', run.id)
            enqueue(tasks.run_inquiry, run.id)
    except IntegrityError:
        existing = WorkflowRun.objects.filter(owner=request.user, idempotency_key=key).first()
        if existing:
            return existing_response(existing)
        raise
    run.refresh_from_db()
    return Response(WorkflowSerializer(run).data, status=201)


class DraftViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = EmailDraft.objects.all().order_by('-created_at')
    serializer_class = DraftSerializer

    def get_queryset(self):
        return self.queryset.filter(owner=self.request.user)

    def partial_update(self, request, pk=None):
        with transaction.atomic():
            draft = self.get_queryset().select_for_update().get(pk=self.get_object().pk)
            if draft.status != 'pending':
                return Response({'detail': 'Only pending drafts can be edited.'}, status=409)
            serializer = self.get_serializer(draft, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
            return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        draft = self.get_object()
        with transaction.atomic():
            changed = EmailDraft.objects.filter(id=draft.id, status='pending').update(status='approved', approved_at=timezone.now())
            if not changed:
                return Response({'detail': 'Only pending drafts can be approved.'}, status=409)
            agents.audit(request.user.id, 'email.approved', draft.id)
            enqueue(tasks.deliver_draft, draft.id)
        draft.refresh_from_db()
        return Response(self.get_serializer(draft).data)

    @action(detail=True, methods=['post'])
    def retry(self, request, pk=None):
        draft = self.get_object()
        if request.data.get('delivery_verified') is not True:
            return Response({'detail': 'Verify the previous delivery and set delivery_verified to true.'}, status=400)
        with transaction.atomic():
            changed = EmailDraft.objects.filter(id=draft.id, status='failed').update(status='approved', error='')
            if not changed:
                return Response({'detail': 'Only failed deliveries can be retried.'}, status=409)
            agents.audit(request.user.id, 'email.retry', draft.id)
            enqueue(tasks.deliver_draft, draft.id)
        draft.refresh_from_db()
        return Response(self.get_serializer(draft).data)


class ActivityViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = ActivitySerializer
    def get_queryset(self):
        return Activity.objects.filter(owner=self.request.user)


class DocumentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin,
                      mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = DocumentSerializer
    throttle_classes = [AITrottle]

    def get_queryset(self):
        return KnowledgeDocument.objects.filter(owner=self.request.user).order_by('-created_at')

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        content = serializer.validated_data['content']
        parts = [content[i:i+1200] for i in range(0, len(content), 1050)]
        try:
            vectors = [agents.embed(part) for part in parts]
        except Exception:
            logger.exception('Knowledge embedding failed')
            return Response({'detail': 'Unable to embed document.'}, status=502)
        with transaction.atomic():
            document = serializer.save(owner=request.user)
            KnowledgeChunk.objects.bulk_create([KnowledgeChunk(owner=request.user, document=document,
                position=i, content=part, embedding=vector, embedding_model=agents.embedding_model())
                for i, (part, vector) in enumerate(zip(parts, vectors))])
            agents.audit(request.user.id, 'knowledge.created', document.id)
        return Response(self.get_serializer(document).data, status=201)


@api_view(['POST'])
@throttle_classes([AITrottle])
def report(request):
    try:
        return Response(agents.analytics(request.user.id))
    except Exception:
        logger.exception('Analytics failed')
        return Response({'detail': 'Unable to generate analytics.'}, status=502)
