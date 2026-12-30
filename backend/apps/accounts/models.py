from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower

from common.models import BaseModel
from common.time import validate_timezone


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()
        return user

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)


class User(AbstractBaseUser, BaseModel):
    class Status(models.TextChoices):
        ACTIVE = "active"
        DISABLED = "disabled"
        DELETED = "deleted"

    email = models.EmailField(max_length=254, unique=True)
    full_name = models.CharField(max_length=200)
    locale = models.CharField(max_length=10, default="fr-BE")
    timezone = models.CharField(max_length=64, default="Europe/Brussels", validators=[validate_timezone])
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    mfa_enabled = models.BooleanField(default=False)
    is_platform_admin = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)
    last_login = None

    objects = UserManager()
    USERNAME_FIELD = "email"

    class Meta:
        db_table = "user"
        constraints = [models.UniqueConstraint(Lower("email"), name="user_email_ci_uniq")]

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE

    @property
    def display_name(self):
        return "Utilisateur supprimé" if self.status == self.Status.DELETED else self.full_name

    @property
    def mfa_required(self) -> bool:
        if self.is_platform_admin:
            return True
        from apps.organizations.access import has_privileged_role

        return has_privileged_role(self)


class PasswordResetToken(BaseModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "password_reset_token"
