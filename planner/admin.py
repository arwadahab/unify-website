from django.contrib import admin
from .models import Assessment, Course, GPAStart, GPASnapshot, Lecture, Note, ProgramCourse, Subject, Task

admin.site.register(Task)
admin.site.register(Lecture)
admin.site.register(GPAStart)
admin.site.register(GPASnapshot)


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


@admin.register(Assessment)
class AssessmentAdmin(admin.ModelAdmin):
    list_display = ("title", "subject", "subject_user", "type", "due_at", "weight", "status")
    list_filter = ("type", "status")
    search_fields = ("title", "subject__course__code", "subject__course__name", "subject__user__username")

    @admin.display(description="User")
    def subject_user(self, assessment):
        return assessment.subject.user


@admin.register(Note)
class NoteAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "subject", "lecture", "updated_at")
    list_filter = ("subject__term", "lecture__day_of_week")
    search_fields = ("title", "body", "user__username", "subject__course__code", "subject__course__name")
