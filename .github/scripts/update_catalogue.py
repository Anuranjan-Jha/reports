"""Regenerate only the marked sections of the public report catalogue."""
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import re
import subprocess
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
REPO = "https://github.com/Anuranjan-Jha/reports"
PAGES = "https://anuranjan-jha.github.io/reports"
START = "<!-- BEGIN AUTO CATALOGUE -->"
END = "<!-- END AUTO CATALOGUE -->"
FUTURE_START = "<!-- BEGIN AUTO EMPTY FOLDERS -->"
FUTURE_END = "<!-- END AUTO EMPTY FOLDERS -->"


def escape(value):
    """Keep user-supplied metadata and filenames on a single Markdown cell."""
    value = " ".join(str(value).split())
    return (value.replace("\\", "\\\\").replace("|", "\\|")
            .replace("[", "\\[").replace("]", "\\]")
            .replace("<", "&lt;").replace(">", "&gt;"))


def get_field(text, name):
    """Accept the original bold-label README and newer metadata table."""
    key = re.escape(name)
    for pattern in (
        rf"^\|\s*{key}\s*\|\s*(.*?)\s*\|\s*$",
        rf"^\*\*{key}:\*\*\s*(.*?)\s*$",
    ):
        match = re.search(pattern, text, re.MULTILINE | re.IGNORECASE)
        if match:
            value = match.group(1).strip()
            if value.startswith("[") and value.endswith("]"):
                return ""  # unfilled template label
            return value
    return ""


def report_metadata(text):
    title = get_field(text, "Title")
    if not title:
        match = re.search(r"^##\s+(.+)$", text, re.MULTILINE)
        if match and match.group(1).strip() not in {
            "PDF and citation", "Upload and update checklist",
            "Version history", "Reuse for future work",
        }:
            title = match.group(1).strip()
    if title and not title.lower().startswith("technical report:"):
        title = "Technical Report: " + title
    authors = get_field(text, "Authors")
    doi = get_field(text, "Concept DOI")
    return title, authors, doi


def existing_dois(text):
    """Retain previously recorded DOIs if an individual README is still blank."""
    result = {}
    for line in text.splitlines():
        if not line.startswith("| [TR-"):
            continue
        cells = re.split(r"(?<!\\)\|", line)[1:-1]
        if len(cells) != 4:
            continue
        match = re.match(r"\s*\[TR-(\d+)\]", cells[0])
        if match:
            result[int(match.group(1))] = cells[3].strip()
    return result


def set_section(text, start, end, content):
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError(f"Missing or duplicate generated section: {start}")
    before, after_start = text.split(start)
    _, after = after_start.split(end)
    return f"{before}{start}\n\n{content}\n\n{end}{after}"


def pdf_files(folder):
    files = sorted(
        (p for p in folder.iterdir()
         if p.is_file() and not p.is_symlink() and p.suffix.lower() == ".pdf"),
        key=lambda p: (p.name.casefold(), p.name),
    )
    # TR-001--003 have legacy report.pdf copies. List their newer named files only.
    if folder.name in {"tr-001", "tr-002", "tr-003"} and len(files) > 1:
        files = [p for p in files if p.name != "report.pdf"]
    return files


def first_pdf_archive_date(root, folder):
    """Use the first PDF-addition commit, not a later revision or rename."""
    metadata = folder / "README.md"
    archived = get_field(metadata.read_text(encoding="utf-8"), "First archived timestamp") if metadata.is_file() else ""
    if archived:
        first = datetime.fromisoformat(archived)
        if first.tzinfo is None:
            raise ValueError(f"Missing timezone in archived timestamp for {folder.name}")
        first = first.astimezone(timezone.utc)
        ist = first.astimezone(ZoneInfo("Asia/Kolkata"))
        return (f'<br><time datetime="{first.isoformat(timespec="seconds")}">'
                f'First archived: {ist.strftime("%d %b %Y")} (IST)</time>')
    result = subprocess.run(
        ["git", "log", "--full-history", "--no-renames", "--diff-filter=A",
         "--format=%cI", "--", f":(icase,glob){folder.name}/*.pdf"],
        cwd=root, capture_output=True, text=True, check=True,
    )
    dates = [datetime.fromisoformat(value) for value in result.stdout.splitlines() if value.strip()]
    if not dates:
        return ""
    first = min(dates).astimezone(timezone.utc)
    ist = first.astimezone(ZoneInfo("Asia/Kolkata"))
    return (f'<br><time datetime="{first.isoformat(timespec="seconds")}">'
            f'First archived: {ist.strftime("%d %b %Y")} (IST)</time>')


def generate(root):
    readme = root / "README.md"
    original = readme.read_text(encoding="utf-8")
    previous_dois = existing_dois(original)
    rows = [
        "| Report ID | Title / status | Files | Concept DOI |",
        "| --- | --- | --- | --- |",
    ]
    empty = []
    folders = sorted(
        (p for p in root.iterdir()
         if p.is_dir() and not p.is_symlink() and re.fullmatch(r"tr-\d{3,}", p.name)),
        key=lambda p: (int(p.name[3:]), p.name),
    )
    for folder in folders:
        number = int(folder.name[3:])
        report = folder.name.upper()
        folder_url = f"{REPO}/tree/main/{folder.name}"
        files = pdf_files(folder)
        if not files:
            empty.append(f"[{report}]({folder_url})")
            continue

        metadata = folder / "README.md"
        metadata_text = metadata.read_text(encoding="utf-8") if metadata.is_file() else ""
        title, authors, doi = report_metadata(metadata_text)
        paper_date = get_field(metadata_text, "Associated paper date")
        paper_label = ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", paper_date):
            try:
                datetime.strptime(paper_date, "%Y-%m-%d")
                paper_label = f"<br>Associated paper date: {paper_date}"
            except ValueError:
                pass
        description = f"**{escape(title)}**" if title else "**Technical report — title pending**"
        if authors:
            description += " — " + escape(authors)
        elif not title:
            description += " (metadata pending)"
        # Never infer a DOI from the filename, or from a version DOI.
        previous = previous_dois.get(number, "")
        pending = {"", "not registered", "not yet registered", "pending", "n/a"}
        if doi.lower() in pending and previous.lower() not in pending:
            doi = previous
        elif doi.lower() in pending:
            doi = "Not yet registered"
        doi = doi.replace("|", "\\|")  # allow DOI Markdown links
        links = []
        for file in files:
            path = f"{folder.name}/{quote(file.name, safe='')}"
            label = escape(file.name)
            links.append(f"[{label}]({PAGES}/{path}) · [GitHub]({REPO}/blob/main/{path})")
        rows.append(
            f"| [{report}]({folder_url}) | {description} | "
            f"{'<br>'.join(links)}{first_pdf_archive_date(root, folder)}{paper_label} | {doi} |"
        )

    if len(rows) == 2:
        rows.append("| — | No PDFs deposited | — | — |")
    updated = set_section(original, START, END, "\n".join(rows))
    empty_text = " · ".join(empty) if empty else "None. Create the next numbered report folder."
    updated = set_section(
        updated, FUTURE_START, FUTURE_END,
        "**Future report templates (no PDFs deposited):** " + empty_text,
    )
    if updated != original:
        readme.write_text(updated, encoding="utf-8")
    print(f"Catalogue: {len(folders) - len(empty)} report(s), {len(empty)} empty folder(s).")


if __name__ == "__main__":
    generate(ROOT)
