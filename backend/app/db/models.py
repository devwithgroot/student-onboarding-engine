"""Import every model so Base.metadata is complete (used by Alembic and tests)."""

from app.modules.admin.models import AppSetting, AttentionItem, AuditLog  # noqa: F401
from app.modules.auth.models import User  # noqa: F401
from app.modules.engagement.models import StudyLog  # noqa: F401
from app.modules.notifications.models import (  # noqa: F401
    DeliveryAttempt,
    MessageTemplate,
    Notification,
    ProviderMessage,
)
from app.modules.onboarding.models import (  # noqa: F401
    AppEvent,
    Enrollment,
    OnboardingToken,
    Parent,
    StateTransition,
    Student,
)
from app.modules.payments.models import Payment, WebhookEvent  # noqa: F401
from app.modules.questionnaire.models import (  # noqa: F401
    QuestionnaireAnswer,
    QuestionnaireSession,
    QuestionnaireVersion,
)
from app.modules.scheduling.models import Job  # noqa: F401
