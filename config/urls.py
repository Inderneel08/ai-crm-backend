from django.contrib import admin
from django.urls import include, path
from .auth import LoginView, RefreshView
from crm.views import health

urlpatterns = [
    path('admin/', admin.site.urls),
    path('health/', health),
    path('api/auth/token/', LoginView.as_view(), name='token'),
    path('api/auth/refresh/', RefreshView.as_view(), name='token-refresh'),
    path('api/', include('crm.urls')),
]
