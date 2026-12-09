from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from maintenance.accounts import ProfilePasswordChangeView, SessionLoginView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('login/', SessionLoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('password/', ProfilePasswordChangeView.as_view(), name='password_change'),
    path('', include('maintenance.urls')),
]
