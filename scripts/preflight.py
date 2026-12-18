"""Comprobaciones previas antes de descargar datos o ejecutar el bot.

No modifica nada: verifica entorno, dependencias, configuración, seguridad y
archivos de datos. Devuelve código de salida 1 si alguna comprobación crítica
falla.

Ejemplo:
    python scripts/preflight.py
"""

from __future__ import annotations

import contextlib
import importlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.settings import (  # noqa: E402
    BotSettings,
    ConfigurationError,
    load_settings,
    safety_report,
)

MIN_PYTHON = (3, 12)


def _configure_stdout() -> None:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


class Checker:
    def __init__(self) -> None:
        self.failures = 0

    def check(self, label: str, ok: bool, detail: str = "", critical: bool = True) -> bool:
        status = "OK  " if ok else ("FALLA" if critical else "AVISO")
        suffix = f" — {detail}" if detail else ""
        print(f"[{status}] {label}{suffix}")
        if not ok and critical:
            self.failures += 1
        return ok


def _module_version(name: str) -> str:
    module = importlib.import_module(name)
    return str(getattr(module, "__version__", "desconocida"))


def check_environment(checker: Checker) -> None:
    version = sys.version_info
    checker.check(
        "Python >= 3.12",
        version >= MIN_PYTHON,
        f"{version.major}.{version.minor}.{version.micro}",
    )
    checker.check("Ejecutable del proyecto", True, sys.executable)
    for module, label in (
        ("freqtrade", "Freqtrade"),
        ("talib", "TA-Lib"),
        ("pandas", "pandas"),
        ("numpy", "numpy"),
    ):
        try:
            checker.check(f"{label} importable", True, _module_version(module))
        except Exception as exc:  # ImportError y errores de carga nativa
            checker.check(f"{label} importable", False, str(exc))


def check_config(checker: Checker) -> BotSettings | None:
    try:
        settings = load_settings()
    except (ConfigurationError, FileNotFoundError) as exc:
        checker.check("Configuración válida", False, str(exc))
        return None

    checker.check("Configuración válida", True, settings.config_path or "")
    for label, ok, detail in safety_report(settings):
        checker.check(label, ok, detail)

    audit_path = settings.audit_db_file()
    checker.check(
        "Directorio de auditoría escribible",
        _is_writable(audit_path.parent),
        str(audit_path.parent),
        critical=False,
    )
    return settings


def _is_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".cryptobot_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def check_data(checker: Checker, settings: BotSettings | None) -> None:
    exchange = settings.exchange if settings else "binance"
    data_dir = REPO_ROOT / "user_data" / "data" / exchange
    checker.check("Directorio de datos", data_dir.exists(), str(data_dir), critical=False)
    if not data_dir.exists():
        return
    files = list(data_dir.glob("*.feather"))
    checker.check(
        "Datos OHLCV descargados",
        bool(files),
        f"{len(files)} archivo(s) feather",
        critical=False,
    )
    for timeframe in ("1h", "4h"):
        found = [path for path in files if f"-{timeframe}." in path.name]
        checker.check(
            f"Datos {timeframe}",
            bool(found),
            f"{len(found)} par(es)",
            critical=False,
        )


def check_docker_file(checker: Checker) -> None:
    compose = REPO_ROOT / "docker-compose.yml"
    if not compose.exists():
        checker.check("docker-compose.yml presente", False, "archivo ausente", critical=False)
        return
    try:
        import yaml
    except ImportError:
        checker.check(
            "docker-compose.yml",
            True,
            "presente (PyYAML no instalado: no se valida el YAML)",
            critical=False,
        )
        return
    try:
        with compose.open("r", encoding="utf-8") as handle:
            payload = yaml.safe_load(handle)
        ok = isinstance(payload, dict) and "services" in payload
        checker.check("docker-compose.yml YAML válido", ok, "", critical=False)
    except Exception as exc:
        checker.check("docker-compose.yml YAML válido", False, str(exc), critical=False)


def main() -> int:
    _configure_stdout()
    print("CryptoBot — comprobaciones previas")
    print("=" * 56)
    checker = Checker()
    check_environment(checker)
    settings = check_config(checker)
    check_data(checker, settings)
    check_docker_file(checker)
    print("=" * 56)
    if checker.failures:
        print(f"Resultado: {checker.failures} comprobación(es) crítica(s) fallaron.")
        return 1
    print("Resultado: entorno listo para dry-run y backtesting.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
