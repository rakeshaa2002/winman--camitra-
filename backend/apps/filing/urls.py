from django.urls import path

from . import views

urlpatterns = [
    path("computations/<int:pk>/itr-info", views.itr_info),
    path("computations/<int:pk>/checks.csv", views.checks_csv),
    path("computations/<int:pk>/challans", views.challan_list),
    path("computations/<int:pk>/challans/<int:challan_id>/paid", views.challan_paid),
    path("computations/<int:pk>/challans/<int:challan_id>/crn", views.challan_crn),
    path("computations/<int:pk>/challans/<int:challan_id>/cancel", views.challan_cancel),
    path("computations/<int:pk>/ereturn", views.ereturn),
    path("computations/<int:pk>/filing", views.filing),
    path("computations/<int:pk>/filing/acknowledgement", views.acknowledgement),
    path("computations/<int:pk>/filing/status", views.filing_status),
    path("computations/<int:pk>/filing/intimation", views.intimation),
    path("computations/<int:pk>/filing/close", views.close),
    path("computations/<int:pk>/filing/reopen", views.reopen),
    path("computations/<int:pk>/filing/remarks", views.remarks),
    path("post-filing", views.post_filing),
    path("alerts", views.alert_list),
    path("alerts/<int:alert_id>/seen", views.alert_seen),
]
