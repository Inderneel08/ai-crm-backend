import uuid
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from rest_framework.test import APITestCase, APITransactionTestCase
from .models import Activity, Contact, EmailDraft, KnowledgeChunk, Lead, UserProfile, WorkflowRun


class UserProfileTests(APITestCase):
    def test_registration_leaves_profile_for_creation(self):
        response = self.client.post('/api/createUsers/', {
            'username': 'newuser', 'email': 'newuser@example.com',
            'password': 'Example-Password-729!', 'first_name': 'New', 'last_name': 'User',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(UserProfile.objects.filter(user__username='newuser').exists())

    def test_create_profile(self):
        user = get_user_model().objects.create_user(username='alice', first_name='Alice')
        self.client.force_authenticate(user)
        response = self.client.post('/api/profile/', {
            'company': 'Acme', 'job_title': 'Manager', 'phone': '+1234567890',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsInstance(user.profile.pk, uuid.UUID)
        self.assertEqual(response.data['first_name'], 'Alice')
        self.assertEqual(user.profile.company, 'Acme')
        self.assertEqual(self.client.post('/api/profile/', {}, format='json').status_code, 409)

    def test_view_and_update_profile(self):
        user = get_user_model().objects.create_user(username='alice', first_name='Alice')
        UserProfile.objects.create(user=user)
        self.client.force_authenticate(user)
        response = self.client.get('/api/profile/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['first_name'], 'Alice')
        self.assertEqual(response.data['company'], '')

        response = self.client.patch('/api/profile/', {
            'first_name': 'Alicia', 'company': 'Acme', 'job_title': 'Manager', 'phone': '+1234567890',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        user.refresh_from_db()
        self.assertEqual(user.first_name, 'Alicia')
        self.assertEqual(user.profile.company, 'Acme')
        self.assertEqual(user.profile.job_title, 'Manager')
        self.assertEqual(user.profile.phone, '+1234567890')

    def test_missing_profile_is_not_created(self):
        user = get_user_model().objects.create_user(username='existing')
        self.client.force_authenticate(user)
        response = self.client.get('/api/profile/')
        self.assertEqual(response.status_code, 404)
        self.assertFalse(UserProfile.objects.filter(user=user).exists())


@override_settings(AI_MODE='demo', CELERY_TASK_ALWAYS_EAGER=True,
                   EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class CRMTests(APITransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='alice', password='test-password-123')
        self.other = get_user_model().objects.create_user(username='bob', password='test-password-123')
        self.client.force_authenticate(self.user)

    def inquiry(self, key='request-1'):
        return self.client.post('/api/inquiries/', {'name': 'Sam', 'email': 'sam@example.com',
            'company': 'Acme', 'inquiry': 'We need enterprise pricing.'}, format='json',
            HTTP_IDEMPOTENCY_KEY=key)

    def test_inquiry_approval_and_idempotency(self):
        response = self.inquiry()
        self.assertEqual(response.status_code, 201)
        run = WorkflowRun.objects.get()
        self.assertEqual(run.status, 'completed')
        self.assertEqual(run.lead.score, 80)
        draft = EmailDraft.objects.get()
        self.assertEqual(draft.status, 'pending')
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.inquiry().status_code, 200)
        self.assertEqual(Lead.objects.count(), 1)
        approved = self.client.post('/api/drafts/' + str(draft.id) + '/approve/')
        self.assertEqual(approved.status_code, 200)
        draft.refresh_from_db()
        self.assertEqual(draft.status, 'sent')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.client.post('/api/drafts/' + str(draft.id) + '/approve/').status_code, 409)
        self.assertTrue(Activity.objects.filter(kind='email.sent').exists())

    def test_idempotency_conflict(self):
        self.inquiry()
        response = self.client.post('/api/inquiries/', {'name': 'Sam', 'email': 'sam@example.com',
            'inquiry': 'Different'}, format='json', HTTP_IDEMPOTENCY_KEY='request-1')
        self.assertEqual(response.status_code, 409)

    def test_tenant_isolation(self):
        contact = Contact.objects.create(owner=self.other, name='Private', email='private@example.com')
        self.assertEqual(self.client.get('/api/contacts/' + str(contact.id) + '/').status_code, 404)
        self.assertEqual(self.client.post('/api/leads/', {'contact': str(contact.id), 'inquiry': 'hello'},
            format='json').status_code, 400)
        self.assertEqual(self.client.get('/api/contacts/').data['count'], 0)

    def test_knowledge_and_support(self):
        contact = Contact.objects.create(owner=self.user, name='Sam', email='sam@example.com')
        response = self.client.post('/api/knowledge/', {'title': 'Returns', 'content': 'Returns accepted within 30 days.'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(KnowledgeChunk.objects.count(), 1)
        ticket = self.client.post('/api/tickets/', {'contact': str(contact.id), 'subject': 'Returns',
            'description': 'How do returns work?'}, format='json')
        self.assertEqual(ticket.status_code, 201)
        draft = self.client.post('/api/tickets/' + ticket.data['id'] + '/draft_reply/')
        self.assertEqual(draft.status_code, 201, draft.data)
        self.assertEqual(draft.data['status'], 'pending')
        self.assertEqual(self.client.post('/api/reports/analytics/').status_code, 200)

    def test_draft_edit_and_authentication(self):
        self.inquiry()
        draft = EmailDraft.objects.get()
        path = '/api/drafts/' + str(draft.id) + '/'
        self.assertEqual(self.client.patch(path, {'subject': 'Edited'}, format='json').status_code, 200)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post(path + 'approve/').status_code, 404)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/contacts/').status_code, 401)
        token = self.client.post('/api/auth/token/', {'username': 'alice', 'password': 'test-password-123'}, format='json')
        self.assertEqual(token.status_code, 200)
        self.assertIn('access', token.data)

    def test_subject_rejects_newlines(self):
        self.inquiry()
        draft = EmailDraft.objects.get()
        response = self.client.patch('/api/drafts/' + str(draft.id) + '/', {'subject': 'Hi\r\nBcc: x'}, format='json')
        self.assertEqual(response.status_code, 400)
