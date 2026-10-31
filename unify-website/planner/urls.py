from django.urls import path
from . import views

urlpatterns = [
    # An empty string means the home page
    path("", views.task_list, name="task_list"),
]



