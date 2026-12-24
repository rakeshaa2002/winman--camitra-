from django.urls import path

from . import views

urlpatterns = [path("taxrules", views.rules)]
