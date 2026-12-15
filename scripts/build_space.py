"""Assemble une copie propre du projet dans `dist/space`, prête à publier sur Hugging Face.

    python scripts/build_space.py

Ne publiez PAS directement le dossier de travail : il contient votre PDF et le texte extrait.
Seuls les fichiers listés ici sont copiés, puis la copie est contrôlée.
"""

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "space"
FILES = ["README.md", "LICENSE", "pyproject.toml", "index.html", "style.css", "config.example.yaml", ".gitignore"]
DIRS = ["src", "tests", "scripts"]
ALLOWED = {".py", ".yaml", ".html", ".css", ".js", ".md", ".toml", ""}


def book_sentences() -> list[str]:
    """Phrases assez longues du livre extrait, pour vérifier qu'aucune ne part en ligne."""
    p = ROOT / "data" / "livre.json"
    if not p.exists():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    return [ln["text"].strip("«» ")[:60] for c in raw["chapters"] for s in c["sections"] for ln in s["lines"]
            if len(ln["text"]) > 70 and not ln["text"].startswith("Voici les gains")]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    for f in FILES:
        shutil.copy2(ROOT / f, OUT / f)
    for d in DIRS:
        shutil.copytree(ROOT / d, OUT / d, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    sentences, problems = book_sentences(), []
    for f in OUT.rglob("*"):
        if f.is_dir():
            continue
        if f.suffix not in ALLOWED and f.name not in FILES:
            problems.append(f"type de fichier inattendu : {f.relative_to(OUT)}")
            continue
        text = f.read_text(encoding="utf-8")
        problems += [f"texte du livre dans {f.relative_to(OUT)} : {s}" for s in sentences if s in text]
    if problems:
        shutil.rmtree(OUT)
        sys.exit("Copie annulée :\n" + "\n".join(problems))
    print(f"Copie propre prête : {OUT}")


if __name__ == "__main__":
    main()
