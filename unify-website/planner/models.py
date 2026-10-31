from django.db import models


class Task(models.Model):
    # One column called title, text up to 150 characters
    title = models.CharField(max_length=150)

    def __str__(self):
        # How a task is displayed in the admin list
        return self.title
