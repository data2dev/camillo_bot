from pathlib import Path

import yaml


def load_section(path: Path, name: str):
    with path.open(encoding="utf-8") as source:
        return yaml.safe_load(source)[name]
