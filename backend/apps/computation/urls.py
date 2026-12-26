from django.urls import path

from . import views

urlpatterns = [
    path("computations", views.ComputationList.as_view()),
    path("computations/<int:pk>", views.ComputationDetail.as_view()),
    path("computations/<int:pk>/values", views.set_values),
    path("computations/<int:pk>/rows", views.insert_row),
    path("computations/<int:pk>/rows/<int:row_id>", views.delete_row),
    path("computations/<int:pk>/rows/<int:row_id>/review", views.review_row),
    path("computations/<int:pk>/blocks", views.add_block),
    path("computations/<int:pk>/fix", views.fix),
    path("computations/<int:pk>/salary-names", views.add_salary_name),
    path("computations/<int:pk>/statement/<str:node_key>", views.statement),
    path("computations/<int:pk>/schedule", views.schedule_get),
    path("computations/<int:pk>/schedule/<int:row_id>", views.schedule_put),
    path("computations/<int:pk>/schedule/<int:row_id>/preview", views.schedule_preview),
    path("computations/<int:pk>/status", views.change_status),
    path("computations/<int:pk>/next-return", views.next_return),
    path("computations/<int:pk>/audit", views.audit),
]
