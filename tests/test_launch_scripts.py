"""Os scripts de início citam módulos por nome; se um módulo mudar de pasta, o erro só apareceria ao subir o serviço."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _modules(text):
    found = set(re.findall(r"-m (?:uvicorn )?((?:core|cli)(?:\.\w+)+)", text))
    for package, names in re.findall(r"from (core[\w.]*) import ([\w, ]+)", text):
        for name in names.split(","):
            module = f"{package}.{name.strip()}"
            # `from core.config import settings`: o nome importado pode não ser um módulo.
            spec = importlib.util.find_spec(package)
            is_package = bool(spec and spec.submodule_search_locations)
            found.add(module if is_package else package)
    return found


def test_launch_scripts_only_name_existing_modules():
    files = [*ROOT.glob("*.sh"), *ROOT.glob("*.ps1"), *ROOT.glob("scripts/linux/*.sh"), *ROOT.glob("scripts/windows/*.ps1")]
    named = {(f.name, m) for f in files for m in _modules(f.read_text(encoding="utf-8"))}
    assert ("instalar-autostart.sh", "core.ops.maintenance_restore") in named
    missing = sorted((f, m) for f, m in named if importlib.util.find_spec(m) is None)
    assert missing == []
