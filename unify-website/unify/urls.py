from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    # Ready-made login and logout views from Django (/accounts/login/ ...)
    path("accounts/", include("django.contrib.auth.urls")),
    # Everything else goes to the planner app
    path("", include("planner.urls")),
]
