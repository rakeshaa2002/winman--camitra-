from django.urls import path

from . import views

urlpatterns = [
    path("computations/<int:pk>/items", views.sheet),
    path("computations/<int:pk>/items/form16", views.import_form16),
    path("computations/<int:pk>/items/documents/<str:code>", views.document),
]
