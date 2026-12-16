import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "f1_docs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

USER_AGENT = "F1CourseNLPFetcher/1.1 (https://example.org/f1-nlp-project; student@example.org)"
WIKI_API = "https://en.wikipedia.org/w/api.php"


def safe_get(params: dict, max_retries: int = 4) -> dict:
    """Fetch a MediaWiki API JSON response with retry and backoff handling."""
    url = f"{WIKI_API}?{urllib.parse.urlencode(params)}"

    for attempt in range(max_retries):
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504):
                retry_after = exc.headers.get("Retry-After")
                try:
                    wait_sec = float(retry_after) if retry_after else (2**attempt)
                except ValueError:
                    wait_sec = 2**attempt
                time.sleep(min(wait_sec, 30.0))
                continue
            raise RuntimeError(f"MediaWiki API returned HTTP {exc.code}: {exc.reason}") from exc
        except urllib.error.URLError as exc:
            if attempt == max_retries - 1:
                raise RuntimeError(f"Unable to reach MediaWiki API: {exc.reason}") from exc
            time.sleep(min(2**attempt, 30.0))

    raise RuntimeError(f"Failed to fetch from MediaWiki API after {max_retries} retries.")


def fetch_article_titles(category: str, limit: int = 30) -> list[str]:
    """Fetch article pages (namespace 0) from a Wikipedia category."""
    titles: list[str] = []
    continue_params: dict[str, str | int] = {}

    while len(titles) < limit:
        params: dict[str, str | int] = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": category,
            "cmnamespace": 0,
            "cmtype": "page",
            "cmlimit": min(limit - len(titles), 500),
            "format": "json",
            "formatversion": 2,
        }
        params.update(continue_params)
        data = safe_get(params)
        members = data.get("query", {}).get("categorymembers", [])
        titles.extend(member["title"] for member in members if "title" in member)

        continuation = data.get("continue")
        if not continuation:
            break
        continue_params = continuation

    return titles[:limit]


def clean_filename(title: str) -> str:
    cleaned = re.sub(r"[^\w\s-]", "_", title).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:100] or "untitled"


def save_article_txt(title: str, category_folder: Path, overwrite: bool = False) -> str:
    """Download a plain-text extract and save it as a .txt file.

    Returns one of: 'saved', 'skipped', or 'empty'.
    """
    safe_name = clean_filename(title)
    out_path = category_folder / f"{safe_name}.txt"
    if out_path.exists() and not overwrite:
        return "skipped"

    params = {
        "action": "query",
        "prop": "extracts|info",
        "explaintext": 1,
        "exsectionformat": "wiki",
        "inprop": "url",
        "redirects": 1,
        "titles": title,
        "format": "json",
        "formatversion": 2,
    }
    data = safe_get(params)
    pages = data.get("query", {}).get("pages", [])

    for page in pages:
        extract = (page.get("extract") or "").strip()
        if not extract:
            continue

        canonical_url = page.get(
            "fullurl",
            f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
        )
        header = (
            f"Title: {title}\n"
            f"Source: {canonical_url}\n"
            f"{'=' * 70}\n\n"
        )
        out_path.write_text(header + extract, encoding="utf-8")
        return "saved"

    return "empty"


def main(overwrite: bool = False) -> int:
    """Expand existing F1 corpus folders incrementally without breaking notebook loaders."""
    category_limits = {
        "Race_Report": ("Category:Formula_One_Grands_Prix", 45),
        "Historical_F1_Summary": ("Category:Formula_One_seasons", 80),
        "Technical_&_Sporting_Regulation": ("Category:Formula_One", 30),
    }

    # Targeted extra titles to fill gaps without heavy notebook changes
    extra_titles_by_folder = {
        "Historical_F1_Summary": [
            "2011 Formula One season",
            "2013 Formula One season",
            "2015 Formula One season",
            "2017 Formula One season",
            "2018 Formula One season",
            "2019 Formula One season",
        ],
        "Technical_&_Sporting_Regulation": [
            "Scuderia Ferrari",
            "Red Bull Racing",
            "Mercedes-Benz in Formula One",
            "McLaren",
            "Formula One World Constructors' Champions",
            "Formula One World Drivers' Champions",
        ],
    }

    counts = {"saved": 0, "skipped": 0, "empty": 0}

    for folder_name, (wiki_category, limit) in category_limits.items():
        sub_dir = OUTPUT_DIR / folder_name
        sub_dir.mkdir(parents=True, exist_ok=True)

        titles: list[str] = []
        try:
            titles.extend(fetch_article_titles(wiki_category, limit=limit))
        except RuntimeError as exc:
            print(f"Warning fetching {wiki_category}: {exc}")

        for extra in extra_titles_by_folder.get(folder_name, []):
            if extra not in titles:
                titles.append(extra)

        for title in titles:
            try:
                status = save_article_txt(title, sub_dir, overwrite=overwrite)
                counts[status] += 1
            except RuntimeError as exc:
                print(f"Skipping article '{title}': {exc}")
            time.sleep(0.5)

    print(
        f"Done. Saved: {counts['saved']} | Skipped (already present): {counts['skipped']} "
        f"| Empty: {counts['empty']} | Output dir: {OUTPUT_DIR.resolve()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(overwrite=False))