import os

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_groq import ChatGroq


load_dotenv()


SUPPORTED_PROVIDERS = {"groq", "google_genai"}
REQUEST_TIMEOUT_SECONDS = 60


def _read_requests_per_minute() -> int:
    raw = os.getenv("REQUESTS_PER_MINUTE", "6").strip()
    if not raw:
        raise RuntimeError("REQUESTS_PER_MINUTE is missing. Set a whole number above zero.")
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(
            "REQUESTS_PER_MINUTE must be a whole number above zero."
        ) from None
    if value <= 0:
        raise RuntimeError("REQUESTS_PER_MINUTE must be greater than zero.")
    return value


def _parse_model_setting(model_setting: str) -> tuple[str, str]:
    if ":" not in model_setting:
        raise RuntimeError(
            "MODEL must include a provider, for example groq:llama-3.3-70b-versatile."
        )

    provider, model_name = model_setting.split(":", 1)
    provider = provider.strip().lower()
    model_name = model_name.strip()

    if provider not in SUPPORTED_PROVIDERS:
        supported = ", ".join(sorted(SUPPORTED_PROVIDERS))
        raise RuntimeError(
            f"MODEL has an unsupported provider '{provider}'. Use one of: {supported}."
        )
    if not model_name:
        raise RuntimeError("MODEL is missing the model name after the provider.")
    if any(character.isspace() or ord(character) < 32 for character in model_name):
        raise RuntimeError("MODEL contains an invalid model name.")

    return provider, model_name


def get_model():
    model_setting = os.getenv("MODEL", "").strip()
    if not model_setting:
        raise RuntimeError("MODEL is missing. Set it in .env.")

    requests_per_minute = _read_requests_per_minute()
    provider, model_name = _parse_model_setting(model_setting)

    rate_limiter = InMemoryRateLimiter(
        requests_per_second=requests_per_minute / 60,
        check_every_n_seconds=0.1,
        max_bucket_size=1,
    )

    if provider == "groq":
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is missing. Set it in .env.")
        return ChatGroq(
            model=model_name,
            api_key=api_key,
            max_retries=3,
            timeout=REQUEST_TIMEOUT_SECONDS,
            rate_limiter=rate_limiter,
        )

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing. Set it in .env.")
    return init_chat_model(
        model_name,
        model_provider="google_genai",
        api_key=api_key,
        max_retries=3,
        timeout=REQUEST_TIMEOUT_SECONDS,
        rate_limiter=rate_limiter,
    )


def store_today() -> str:
    value = os.getenv("STORE_TODAY", "").strip()
    if not value:
        raise RuntimeError("STORE_TODAY is missing.")
    return value


if __name__ == "__main__":
    print(get_model().invoke("Reply with exactly: QuickBasket config OK").content)
