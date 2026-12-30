from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('contacts', views.ContactViewSet, basename='contact')
router.register('leads', views.LeadViewSet, basename='lead')
router.register('createUsers', views.UserViewSet, basename='createUser')
router.register('tickets', views.TicketViewSet, basename='ticket')
router.register('workflows', views.WorkflowViewSet, basename='workflow')
router.register('drafts', views.DraftViewSet, basename='draft')
router.register('activities', views.ActivityViewSet, basename='activity')
router.register('knowledge', views.DocumentViewSet, basename='knowledge')
urlpatterns = [
    path('profile/', views.UserViewSet.as_view({
        'get': 'profile', 'patch': 'profile', 'post': 'create_profile',
    }), name='user-profile'),
    path('inquiries/', views.inquiry, name='inquiry'),
    path('reports/analytics/', views.report, name='analytics'),
    path('', include(router.urls)),
]
