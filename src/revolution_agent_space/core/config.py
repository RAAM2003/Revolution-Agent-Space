from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_secret_key: str = "development-only-change-me"
    data_dir: str = ".data"
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "postgresql+psycopg://revolution:localdev@localhost:5432/revolution"
    inference_base_url: str = "http://127.0.0.1:8000"
    inference_model: str = "llama-3.2-3b-instruct"
    inference_max_tokens: int = 1024
    inference_job_timeout_seconds: int = 900
    inference_auth_cookie: str = ""
    model_1_name: str = "Model One"
    model_1_base_url: str = ""
    model_1_api_key: str = ""
    model_1_model: str = ""
    model_2_name: str = "Model Two"
    model_2_base_url: str = ""
    model_2_api_key: str = ""
    model_2_model: str = ""
    model_3_name: str = "Model Three"
    model_3_base_url: str = ""
    model_3_api_key: str = ""
    model_3_model: str = ""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def models(self) -> list[dict[str, str]]:
        local = [{"id": "local-inference", "name": "Local inference service",
                  "base_url": self.inference_base_url, "model": self.inference_model}]
        return local + [{"id": str(i), "name": getattr(self, f"model_{i}_name"),
                 "base_url": getattr(self, f"model_{i}_base_url"), "model": getattr(self, f"model_{i}_model")}
                for i in range(1, 4)]


settings = Settings()
