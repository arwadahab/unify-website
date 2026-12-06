from django.contrib import admin
from .models import Course, ProgramCourse, Subject, Task

admin.site.register(Task)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "credits")
    search_fields = ("code", "name")


@admin.register(ProgramCourse)
class ProgramCourseAdmin(admin.ModelAdmin):
    list_display = ("course", "department", "term_order", "term_name", "level", "kind", "elective_slot")
    search_fields = ("course__code", "course__name", "term_name", "level")
    list_filter = ("department", "kind", "term_order")


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("user", "course", "term", "instructor", "letter_grade", "grade_points")
    search_fields = ("user__username", "user__email", "course__code", "course__name", "term")
    list_filter = ("term", "letter_grade")
