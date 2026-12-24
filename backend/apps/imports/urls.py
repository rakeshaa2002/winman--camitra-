from django.urls import path

from . import views

urlpatterns = [
    path("imports", views.imports),
    path("imports/<int:pk>", views.import_detail),
    path("imports/<int:pk>/password", views.import_password),
    path("imports/<int:pk>/commit", views.import_commit),
    path("imports/<int:pk>/file", views.import_file),
    path("imports/<int:pk>/pages/<int:page>", views.import_page),
    path("computations/<int:pk>/ais", views.ais_comparison),
    path("computations/<int:pk>/carry-forward", views.carry_forward),
    path("clients/<int:client_id>/26as", views.entries_26as),
    path("clients/<int:client_id>/26as/<int:entry_id>", views.entry_26as),
]
