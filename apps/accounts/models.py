import uuid
from django.contrib.auth.models import AbstractUser
from django.db import models


class Organization(models.Model):
    """Top-level tenant boundary."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self) -> str:
        return self.name


class Department(models.Model):
    """Organizational access segment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name='departments'
    )
    name = models.CharField(max_length=255)

    class Meta:
        ordering = ['organization__name', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['organization', 'name'],
                name='unique_department_per_org',
            )
        ]

    def __str__(self) -> str:
        return f"{self.organization.name} - {self.name}"


class User(AbstractUser):
    """Extended auth user linked to organizational tenant and department roles."""

    ROLE_ORG_ADMIN = 'org_admin'
    ROLE_DEPT_LEAD = 'dept_lead'
    ROLE_EMPLOYEE = 'employee'
    ROLE_DEMO_GUEST = 'demo_guest'

    ROLE_CHOICES = [
        (ROLE_ORG_ADMIN, 'Organization Admin'),
        (ROLE_DEPT_LEAD, 'Department Lead'),
        (ROLE_EMPLOYEE, 'Standard Employee'),
        (ROLE_DEMO_GUEST, 'Demo Guest'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='users',
    )
    departments = models.ManyToManyField(
        Department, blank=True, related_name='users'
    )
    role = models.CharField(
        max_length=32, choices=ROLE_CHOICES, default=ROLE_EMPLOYEE
    )
    is_demo = models.BooleanField(default=False)

    @property
    def can_upload_documents(self) -> bool:
        return self.is_superuser or self.role in {
            self.ROLE_ORG_ADMIN,
            self.ROLE_DEPT_LEAD,
        }

    @property
    def can_view_evals(self) -> bool:
        return (
            self.is_superuser
            or self.is_demo
            or self.role in {self.ROLE_ORG_ADMIN, self.ROLE_DEPT_LEAD}
        )

    def get_uploadable_departments(self):
        if not self.organization:
            return Department.objects.none()
        if self.is_superuser or self.role == self.ROLE_ORG_ADMIN:
            return Department.objects.filter(organization=self.organization)
        if self.role == self.ROLE_DEPT_LEAD:
            return self.departments.filter(organization=self.organization)
        return Department.objects.none()

    @property
    def role_label(self) -> str:
        return dict(self.ROLE_CHOICES).get(self.role, 'Standard Employee')
