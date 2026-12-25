from django.urls import path

from . import views

urlpatterns = [
    path("csrf/", views.csrf_view, name="auth-csrf"),
    path("preferences/", views.PreferencesView.as_view(), name="auth-preferences"),
    path("account/", views.AccountView.as_view(), name="auth-account"),
    path("api-keys/", views.ApiKeysView.as_view(), name="auth-api-keys"),
    path("api-keys/<int:pk>/", views.ApiKeyView.as_view(), name="auth-api-key"),
]
