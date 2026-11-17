from django.conf import settings
from django.db import models


class Task(models.Model):
    # Every task belongs to one user; deleting the user deletes their tasks
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=150)
    PRIORITY_CHOICES = [("low", "Low"), ("medium", "Medium"), ("high", "High")]
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="medium")
    due_at = models.DateTimeField(blank=True, null=True)
    is_done = models.BooleanField(default=False)

    def __str__(self):
        # How a task is displayed in the admin list
        return self.title
