import os

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_groq import ChatGroq


load_dotenv()


def get_model():
    model_setting = os.getenv("MODEL", "").strip()
    if not model_setting:
        raise RuntimeError("MODEL is missing. Set it in .env.")

    requests_per_minute = int(os.getenv("REQUESTS_PER_MINUTE", "6"))
    if requests_per_minute <= 0:
        raise RuntimeError("REQUESTS_PER_MINUTE must be greater than zero.")

    rate_limiter = InMemoryRateLimiter(
        requests_per_second=requests_per_minute / 60,
        check_every_n_seconds=0.1,
        max_bucket_size=1,
    )

    if ":" not in model_setting:
        raise RuntimeError("MODEL must include a provider, for example groq:llama-3.3-70b-versatile.")

    provider, model_name = model_setting.split(":", 1)
    provider = provider.strip().lower()
    model_name = model_name.strip()
    if not model_name:
        raise RuntimeError("MODEL is missing the model name.")

    if provider == "groq":
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is missing.")
        return ChatGroq(
            model=model_name,
            api_key=api_key,
            max_retries=3,
            rate_limiter=rate_limiter,
        )

    if provider == "google_genai":
        api_key = os.getenv("GOOGLE_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is missing.")
        return init_chat_model(
            model_name,
            model_provider="google_genai",
            api_key=api_key,
            max_retries=3,
            rate_limiter=rate_limiter,
        )

    raise RuntimeError(f"Unsupported MODEL provider: {provider}")


def store_today() -> str:
    value = os.getenv("STORE_TODAY", "").strip()
    if not value:
        raise RuntimeError("STORE_TODAY is missing.")
    return value


if __name__ == "__main__":
    print(get_model().invoke("Reply with exactly: QuickBasket config OK").content)
