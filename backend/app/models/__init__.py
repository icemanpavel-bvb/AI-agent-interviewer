"""ORM-модели (D-016). Данные платформы (организации, кандидаты, вакансии, отклики) в рабочем
контуре принадлежат HireOS Core; здесь они лежат в той же БД, потому что Core пока заменён
локальной заглушкой (app/core_client). Агентская часть — сценарии, сессии, протоколы, исправления,
решения, трассировка — своя.
"""

from app.models.tables import (  # noqa: F401
    Application,
    AuthToken,
    Candidate,
    CoreMessage,
    Correction,
    Decision,
    InterviewSession,
    LLMTrace,
    Notification,
    Organization,
    ProcessedRequest,
    Protocol,
    ScenarioVersion,
    User,
    Vacancy,
)
