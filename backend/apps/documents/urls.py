from django.urls import path

from . import views

urlpatterns = [
    path("documents", views.documents),
    path("documents/types", views.document_types),
    path("documents/<int:pk>/file", views.document_file),
    path("computations/<int:pk>/rows/<int:row_id>/attach", views.attach),
    path("computations/<int:pk>/document-requests", views.document_requests),
    path("document-requests/<int:req_id>", views.update_request),
    path("computations/<int:pk>/issues/<int:result_id>/acknowledge", views.acknowledge),
    path("validation-rules", views.validation_rules),
]
