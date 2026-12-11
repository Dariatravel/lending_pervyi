import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from kira_public_export import ROOT, apply_snapshot, published_snapshot_path, validate

API = "https://abhazbereg.online/api/public/hotel-layout/"


def fetch_layout(slug):
    try:
        with urlopen(API + slug, timeout=15) as response:
            return validate(json.loads(response.read(2_000_000)), slug)
    except HTTPError as error:
        if error.code == 404 and error.headers.get("X-Hotel-Layout") == "absent":
            return None
        raise


def refresh(page, *, apply, rollback=False):
    slug = page.parent.name
    snapshot = published_snapshot_path(slug)
    baseline = snapshot.with_suffix(".html")
    data = None if rollback else fetch_layout(slug)
    if data is None and not snapshot.exists():
        return
    current = page.read_text(encoding="utf-8")
    previous_source = baseline.read_text(encoding="utf-8") if baseline.exists() else current
    if snapshot.exists():
        if not baseline.exists():
            raise ValueError("Отсутствует исходная страница")
        previous = json.loads(snapshot.read_text(encoding="utf-8"))
        if current != apply_snapshot(previous_source, previous, slug, preserve_empty=True):
            raise ValueError("Страницу изменили после выгрузки. Сначала сверьте изменения с исходной версией.")
    if data is None:
        if apply:
            page.write_text(previous_source, encoding="utf-8")
            snapshot.unlink()
            baseline.unlink()
        return
    refreshed = apply_snapshot(previous_source, data, slug, preserve_empty=True)
    if apply:
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        if not baseline.exists():
            baseline.write_text(current, encoding="utf-8")
        snapshot.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        page.write_text(refreshed, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    pages = [page for page in sorted((ROOT / "hotels").glob("*/index.html"))
             if re.fullmatch(r"[a-z0-9-]{1,120}", page.parent.name)
             and ("hotel-media-section" in page.read_text(encoding="utf-8")
                  or published_snapshot_path(page.parent.name).exists())]
    with ThreadPoolExecutor(max_workers=6) as pool:
        pending = {page: pool.submit(refresh, page, apply=args.apply, rollback=args.rollback) for page in pages}
        errors = []
        for page, task in pending.items():
            try:
                task.result()
            except (OSError, URLError, ValueError, TimeoutError) as error:
                errors.append(f"{page.parent.name}: {error}")
    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    main()
