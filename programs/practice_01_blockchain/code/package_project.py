"""Bundle submission sources and evidence without temporary browser pages."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

work = Path(__file__).resolve().parent.parent
archive = work / "artifacts" / "practice_01_blockchain.zip"
include = [work / "README.md", work / "report.md", work / "metadata.yaml"]
for folder in ("code", "tests", "images", "artifacts"):
    include.extend(p for p in (work / folder).rglob("*") if p.is_file())
include = [p for p in include if p != archive and "__pycache__" not in p.parts and p.suffix != ".html"]
with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
    for path in sorted(set(include)):
        bundle.write(path, Path("practice_01_blockchain") / path.relative_to(work))
print(f"Created {archive} ({archive.stat().st_size} bytes)")
