"""Settings, read once from the environment. Every limit that protects a public deployment lives here."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path = Path(__file__).resolve().parent.parent / ".env") -> None:
    """Minimal .env reader: KEY=value lines, '#' comments; real environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split(" #", 1)[0].strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Limits:
    max_files: int = 6
    max_file_mb: float = 5.0
    max_total_mb: float = 12.0
    max_urls: int = 5
    max_pages_per_url: int = 4
    max_page_kb: int = 1500
    max_corpus_chars: int = 600_000
    max_chunks: int = 2_500
    max_llm_calls_per_run: int = 120
    max_run_minutes: int = 25
    max_council_roles: int = 6
    max_council_options: int = 6
    max_council_rounds: int = 3
    max_questions: int = 6
    project_ttl_hours: int = 48


@dataclass(frozen=True)
class DemoKey:
    """The owner's key, offered to visitors for a limited trial."""

    provider: str = ""
    api_key: str = ""
    model: str = ""
    base_url: str = ""
    plans_per_client: int = 4
    runs_per_client: int = 1
    runs_per_day: int = 40

    @property
    def enabled(self) -> bool:
        return bool(self.provider and self.api_key)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    limits: Limits = field(default_factory=Limits)
    demo: DemoKey = field(default_factory=DemoKey)
    allow_private_urls: bool = False
    trust_proxy: bool = False


def load_settings() -> Settings:
    data_dir = Path(os.getenv("AVANT_DATA_DIR", Path(__file__).resolve().parent.parent / "var"))
    data_dir.mkdir(parents=True, exist_ok=True)
    limits = Limits(
        max_llm_calls_per_run=_int("AVANT_MAX_LLM_CALLS", Limits.max_llm_calls_per_run),
        max_run_minutes=_int("AVANT_MAX_RUN_MINUTES", Limits.max_run_minutes),
        project_ttl_hours=_int("AVANT_PROJECT_TTL_HOURS", Limits.project_ttl_hours),
    )
    demo = DemoKey(
        provider=os.getenv("DEMO_LLM_PROVIDER", "").strip().lower(),
        api_key=os.getenv("DEMO_LLM_API_KEY", "").strip(),
        model=os.getenv("DEMO_LLM_MODEL", "").strip(),
        base_url=os.getenv("DEMO_LLM_BASE_URL", "").strip(),
        plans_per_client=_int("DEMO_PLANS_PER_CLIENT", 4),
        runs_per_client=_int("DEMO_RUNS_PER_CLIENT", 1),
        runs_per_day=_int("DEMO_RUNS_PER_DAY", 40),
    )
    return Settings(
        data_dir=data_dir,
        limits=limits,
        demo=demo,
        allow_private_urls=os.getenv("AVANT_ALLOW_PRIVATE_URLS", "0") == "1",
        trust_proxy=os.getenv("AVANT_TRUST_PROXY", "0") == "1",
    )


SETTINGS = load_settings()
