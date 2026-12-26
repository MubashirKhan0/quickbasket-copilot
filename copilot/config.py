import os
import sys

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_groq import ChatGroq
from pinecone import Pinecone


load_dotenv()


SUPPORTED_PROVIDERS = {"groq", "google_genai"}
REQUEST_TIMEOUT_SECONDS = 60
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_EMBEDDING_DIM = 768
DEFAULT_PINECONE_INDEX = "quickbasket-help"
DEFAULT_PINECONE_NAMESPACE = "quickbasket_help"
DEFAULT_PINECONE_CLOUD = "aws"
DEFAULT_PINECONE_REGION = "us-east-1"
DEFAULT_DB_PATH = "db/quickbasket.db"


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


def _read_positive_int_setting(name: str, default: str) -> int:
    raw = os.getenv(name, default).strip()
    if not raw:
        raise RuntimeError(f"{name} is missing. Set a whole number above zero.")
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number above zero.") from None
    if value <= 0:
        raise RuntimeError(f"{name} must be greater than zero.")
    return value


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    """Return the configured Gemini embeddings model (no task_type override)."""
    model = os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip()
    if not model:
        raise RuntimeError("EMBEDDING_MODEL is missing. Set it in .env.")
    if ":" in model and model.split(":", 1)[0].lower() == "fastembed":
        raise RuntimeError(
            "EMBEDDING_MODEL uses the fastembed backup, which is not installed. "
            "Use gemini-embedding-001 or ask the lead to add fastembed."
        )
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing. Set it in .env.")
    dimension = _read_positive_int_setting("EMBEDDING_DIM", str(DEFAULT_EMBEDDING_DIM))
    return GoogleGenerativeAIEmbeddings(
        model=model,
        google_api_key=api_key,
        output_dimensionality=dimension,
    )


def get_db_path() -> str:
    """Return the SQLite database path from settings (DB_PATH)."""
    configured = os.getenv("DB_PATH", "").strip()
    if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        if configured.startswith("/tmp/"):
            return configured
        return "/tmp/quickbasket.db"
    if configured:
        return configured
    return DEFAULT_DB_PATH


def get_pinecone_settings() -> dict[str, str]:
    """Return Pinecone index, namespace and serverless location from settings."""
    defaults = {
        "index": ("PINECONE_INDEX", DEFAULT_PINECONE_INDEX),
        "namespace": ("PINECONE_NAMESPACE", DEFAULT_PINECONE_NAMESPACE),
        "cloud": ("PINECONE_CLOUD", DEFAULT_PINECONE_CLOUD),
        "region": ("PINECONE_REGION", DEFAULT_PINECONE_REGION),
    }
    settings: dict[str, str] = {}
    for key, (env_name, default) in defaults.items():
        value = os.getenv(env_name, "").strip() or default
        settings[key] = value
    return settings


def get_vector_client() -> Pinecone:
    """Return the Pinecone client created from settings."""
    api_key = os.getenv("PINECONE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("PINECONE_API_KEY is missing. Set it in .env.")
    return Pinecone(api_key=api_key)


def check_rag() -> str:
    """Embed one short query and verify Pinecone is reachable."""
    embeddings = get_embeddings()
    vector = embeddings.embed_query("QuickBasket help center check")
    client = get_vector_client()
    settings = get_pinecone_settings()
    client.has_index(settings["index"])
    return f"Embedding length: {len(vector)}\nPinecone OK"


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "rag":
        try:
            print(check_rag())
        except Exception as exc:
            print(f"RAG check failed: {exc}")
            raise SystemExit(1) from None
    else:
        print(get_model().invoke("Reply with exactly: QuickBasket config OK").content)
