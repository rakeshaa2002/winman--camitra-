from django.urls import path

from . import views

urlpatterns = [
    path("clients/<int:client_id>/credential", views.credential),
    path("clients/<int:client_id>/portal/download", views.download),
    path("portal/requests", views.pending),
    path("portal/requests/<int:pk>", views.pending_one),
]
