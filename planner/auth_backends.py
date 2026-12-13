from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class UsernameOrCodeBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = username
        if identifier is None:
            identifier = kwargs.get(get_user_model().USERNAME_FIELD)
        if identifier is None or password is None:
            return None

        identifier = str(identifier).strip()
        if not identifier:
            return None

        user_model = get_user_model()
        user = user_model._default_manager.filter(username__iexact=identifier).order_by("pk").first()
        if user is None:
            user = user_model._default_manager.filter(profile__code__iexact=identifier).order_by("pk").first()
        if user is not None and user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
