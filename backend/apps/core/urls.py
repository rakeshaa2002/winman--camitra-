from django.urls import path

from . import views

urlpatterns = [
    path("auth/login", views.login),
    path("auth/logout", views.logout),
    path("me", views.me),
    path("statuses", views.status_list),
    path("clients", views.ClientList.as_view()),
    path("clients/<int:pk>", views.ClientDetail.as_view()),
    path("clients/<int:pk>/audit", views.client_audit),
]
