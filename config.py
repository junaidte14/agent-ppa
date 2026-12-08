
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Settings:
    model: str
    groq_api_key: str | None

def load_settings() -> Settings:
    model = os.getenv("LLM_Model")

    if not model:
        raise ValueError(
            "LLM Model is missing. "
            "Please define it inside the .env file."
        )

    groq_api_key = os.getenv("GROQ_API_KEY")

    return Settings(
        model=model,
        groq_api_key=groq_api_key.strip() if groq_api_key else None,
    )


settings = load_settings()
