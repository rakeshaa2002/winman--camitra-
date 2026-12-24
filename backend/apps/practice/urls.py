from django.urls import path

from . import views

urlpatterns = [
    path("settings", views.settings_page),
    path("computations/<int:pk>/changes", views.changes_list),
    path("computations/<int:pk>/changes.csv", views.changes_csv),
    path("computations/<int:pk>/regime-option", views.option),
    path("computations/<int:pk>/search", views.search),
    path("where", views.where),
    path("reference", views.reference),
    path("pipeline", views.pipeline_list),
    path("pipeline/<int:pk>", views.pipeline_one),
]
