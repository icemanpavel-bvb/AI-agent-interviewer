"""Настройки приложения: переменные окружения и файл .env в корне репозитория."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    # Значения по умолчанию — только для локальной разработки; в .env задаются настоящие.
    # SQLite-файл в storage/ (D-016); для PostgreSQL — postgresql+psycopg://…
    database_url: str = f"sqlite:///{ROOT / 'storage' / 'hireos.db'}"
    # ФТ-02: ссылка на интервью действует 3 календарных дня с момента отправки приглашения.
    invite_ttl_days: int = 3
    # Срок жизни входа в кабинет рекрутера, часов.
    auth_ttl_hours: int = 12
    # Демо-данные при первом запуске: организация, рекрутер, вакансии из scenarios/*.json.
    seed_demo_data: bool = True
    seed_recruiter_email: str = "recruiter@demo.local"
    seed_recruiter_password: str = "demo"
    # Фоновые проверки (напоминания, истёкшие ссылки, повтор протоколов), секунд; 0 — выключить.
    sweep_interval_seconds: int = 60

    llm_provider: str = "ollama"
    llm_model: str = "gigachat-lightning"
    ollama_url: str = "http://localhost:11434"
    llm_temperature: float = 0.0
    llm_num_ctx: int = 4096
    # Ответ анализа — JSON с цитатой по каждому пункту (до 6): 400 токенов с запасом.
    llm_num_predict: int = 600
    llm_warmup_on_start: bool = True
    # Облачные модели и ключи к ним (D-013): путь от корня репозитория, файл в .gitignore.
    llm_keys_file: str = "llm_keys.json"
    # Верхняя граница ответа облачной модели: модели с «размышлением» тратят токены на рассуждения,
    # 600 им не хватает (D-014). Платят только за реально сгенерированное.
    llm_cloud_max_tokens: int = 4000

    scenarios_dir: str = "scenarios"
    demo_mode: bool = False
    # Адрес, по которому кандидат открывает ссылку (интерфейс Vite в разработке).
    public_base_url: str = "http://localhost:5173"

    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")


settings = Settings()
