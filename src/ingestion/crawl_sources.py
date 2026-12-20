#=========================
#      Imports
#=========================
# Load tools for command-line arguments, HTTP requests, HTML parsing, and file storage.
import argparse
import csv
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


#=========================
#      Configuration
#=========================
# Define project paths, request limits, supported images, and source-specific settings.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_REGISTER = PROJECT_ROOT / "reports/docs/SOURCE_REGISTER.csv"
REQUEST_DELAY_SECONDS = 2
REQUEST_TIMEOUT_SECONDS = 15
IMAGE_DIRECTORY = PROJECT_ROOT / "data/raw/images"
RESULT_DIRECTORY = PROJECT_ROOT / "data/raw/crawled"
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024
ESTJT_ARCHIVE_URL = "https://www.estjt.ir/category/notices-and-circulars/"
ESTJT_SELECTION_FILE = PROJECT_ROOT / "data/raw/estjt-selected-urls.jsonl"
MAX_ESTJT_ARTICLES = 20
TGJU_SELECTION_FILE = PROJECT_ROOT / "data/raw/tgju-selected-urls.jsonl"
TGJU_WAIT_SECONDS = 30
APPROVED_SNAPSHOT_HASHES = {
    "S001": "034746661558cf394a707e3c928fbf29ced5c70336729a87a4e56f73312a353b",
    "S002": "c761842a64ec38ae617ca92c79f3c722dfc5a044743305e55e3b7e13195b7e58",
    "S007": "388884a9c93bd8b2fe5b485d549792186fc6b5190c9522153d242864e1964f20",
}


#============================
#      Shared Helpers
#============================
# Save selected source records as one JSON object per line.
def write_selection(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as selection_file:
        for record in records:
            selection_file.write(json.dumps(record, ensure_ascii=False) + "\n")


# Save each successful crawl with its metadata and keep earlier results.
def save_result(result):
    RESULT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    result_path = RESULT_DIRECTORY / f"{result['source_id']}.jsonl"
    with result_path.open("a", encoding="utf-8") as result_file:
        result_file.write(json.dumps(result, ensure_ascii=False) + "\n")


# Read the MIME type without parameters such as the character encoding.
def response_content_type(response):
    return response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()


def read_approved_snapshot(source, reason):
    source_id = source["source_id"]
    expected_hash = APPROVED_SNAPSHOT_HASHES.get(source_id)
    if expected_hash is None:
        raise ValueError(f"No approved snapshot is registered for {source_id}.")
    path = RESULT_DIRECTORY / f"{source_id}.jsonl"
    content = path.read_bytes()
    actual_hash = hashlib.sha256(content).hexdigest()
    if actual_hash != expected_hash:
        raise ValueError(f"Approved snapshot for {source_id} has changed.")

    records = []
    for line in content.decode("utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict) or record.get("source_id") != source_id:
            raise ValueError(f"Invalid snapshot record for {source_id}.")
        for image in record.get("images", []):
            image_path = (PROJECT_ROOT / image["path"]).resolve()
            if not image_path.is_relative_to(IMAGE_DIRECTORY.resolve()):
                raise ValueError("Snapshot image path is outside the image directory.")
            if hashlib.sha256(image_path.read_bytes()).hexdigest() != image["sha256"]:
                raise ValueError(f"Snapshot image has changed: {image['path']}.")
        record["snapshot"] = {
            "path": str(path.relative_to(PROJECT_ROOT)),
            "sha256": actual_hash,
            "approval": "user approved on 2026-12-20",
            "reason": reason,
            "used_at": datetime.now(timezone.utc).isoformat(),
        }
        records.append(record)
    if not records:
        raise ValueError(f"Approved snapshot for {source_id} is empty.")
    return records


#========================
#      TGJU Crawler
#========================
# Open the TGJU page in headless Chrome and wait for its analysis cards to load.
def load_tgju_page(url):
    try:
        from selenium import webdriver
        from selenium.common.exceptions import TimeoutException, WebDriverException
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions
        from selenium.webdriver.support.ui import WebDriverWait
    except ImportError as error:
        raise ValueError("Selenium is not installed; install the project requirements.") from error

    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--disable-dev-shm-usage")
    driver = None
    try:
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(TGJU_WAIT_SECONDS)
        driver.get(url)
        WebDriverWait(driver, TGJU_WAIT_SECONDS).until(
            expected_conditions.presence_of_element_located(
                (By.CSS_SELECTOR, ".dashboard-widgets-technical-list .tgju-widget.post")
            )
        )
        return driver.page_source.encode("utf-8")
    except TimeoutException as error:
        raise ValueError("TGJU analyses did not load before the timeout.") from error
    except WebDriverException as error:
        raise ValueError(f"TGJU browser error: {error.msg}") from error
    except RuntimeError as error:
        raise ValueError(f"TGJU browser setup error: {error}") from error
    finally:
        if driver is not None:
            driver.quit()


# Extract relevant gold and currency analyses from the loaded listing HTML.
def extract_tgju_analyses(html_content, source):
    document = BeautifulSoup(html_content, "html.parser")
    cards = document.select(".dashboard-widgets-technical-list .tgju-widget.post")
    if not cards:
        raise ValueError("No TGJU analyses found in the HTML. Save the fully loaded page and use --tgju-html.")

    results = []
    seen_urls = set()
    for card in cards:
        link = card.select_one(".post-row-title-content > a.h2[href]")
        body = card.select_one(".post-row-body")
        if link is None or body is None:
            continue
        # Keep unique TGJU analysis links and skip unrelated cards.
        url = urljoin(source["url"], link["href"])
        address = urlparse(url)
        if address.scheme != "https" or address.hostname != "www.tgju.org":
            continue
        if not address.path.startswith("/panel/technical/view/") or url in seen_urls:
            continue
        title = link.get_text(" ", strip=True)
        text = body.get_text("\n", strip=True)
        category = card.select_one(".post-row-title-tag > a")
        category_text = category.get_text(" ", strip=True) if category else ""
        if not any(word in title + " " + category_text for word in ("طلا", "سکه", "ارز", "دلار", "یورو", "درهم", "انس")):
            continue
        if not text:
            continue
        seen_urls.add(url)
        # Store the analysis text with its source and content hash.
        results.append({
            "source_id": source["source_id"],
            "source_url": url,
            "canonical_url": url,
            "title": title,
            "publisher": None,
            "published_at": None,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "content_type": "text/html",
            "content_sha256": hashlib.sha256(str(card).encode("utf-8")).hexdigest(),
            "content_hash_basis": "serialized_listing_card_utf8",
            "text": text,
            "images": [],
            "ocr_required": False,
            "content_origin": "listing_html",
        })
        if len(results) == 20:
            break
    if not results:
        raise ValueError("No relevant TGJU analyses with readable text found.")
    return results


# Load a saved or live TGJU listing, then save its selected URLs.
def fetch_tgju_analyses(source, html_path):
    if html_path:
        html_content = html_path.read_bytes()
    else:
        html_content = load_tgju_page(source["url"])

    results = extract_tgju_analyses(html_content, source)
    # A saved HTML file does not provide a verified retrieval time.
    if html_path:
        for result in results:
            result["retrieved_at"] = None
            result["content_origin"] = "saved_listing_html"
    else:
        for result in results:
            result["content_origin"] = "selenium_listing_html"
    selection = []
    for result in results:
        selection.append({
            "source_id": result["source_id"],
            "title": result["title"],
            "url": result["source_url"],
        })
    write_selection(TGJU_SELECTION_FILE, selection)
    return results


#========================
#      Estjt Archive
#========================
# Find unique Estjt article titles and URLs in an archive page.
def discover_estjt_articles(html_content):
    document = BeautifulSoup(html_content, "html.parser")
    archive = document.select_one("main#archive-page")
    if archive is None:
        raise ValueError("The HTML file is not a supported Estjt archive page.")

    articles = []
    seen_urls = set()
    for post in archive.select("div.archive-post"):
        link = post.select_one("a[href]")
        title = post.select_one("h4.post-title")
        if link is None or title is None:
            continue
        url = urljoin("https://www.estjt.ir/", link["href"])
        address = urlparse(url)
        if address.scheme != "https" or address.hostname != "www.estjt.ir":
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        articles.append({"title": title.get_text(" ", strip=True), "url": url})
    if not articles:
        raise ValueError("No articles found in the Estjt archive page.")
    return articles


# Fetch the archive and save the selected article URLs.
def fetch_estjt_archive(session, source):
    response = session.get(
        ESTJT_ARCHIVE_URL, timeout=REQUEST_TIMEOUT_SECONDS, allow_redirects=False
    )
    response.raise_for_status()
    if 300 <= response.status_code < 400:
        raise ValueError("Archive redirects require manual review.")
    content_type = response_content_type(response)
    if content_type not in ("text/html", "application/xhtml+xml"):
        raise ValueError(f"Unsupported archive content type: {content_type or 'missing'}.")

    articles = discover_estjt_articles(response.content)[:MAX_ESTJT_ARTICLES]
    selection = []
    for article in articles:
        selection.append({"source_id": source["source_id"], **article})
    write_selection(ESTJT_SELECTION_FILE, selection)
    return articles


#==========================
#      Source Validation
#==========================
# Read requested sources and check their registered permission and crawl route.
def read_sources(source_ids):
    with SOURCE_REGISTER.open(encoding="utf-8-sig", newline="") as source_file:
        sources = list(csv.DictReader(source_file))

    selected_sources = []

    for source_id in source_ids:
        source = next((item for item in sources if item["source_id"] == source_id), None)
        if source is None:
            raise ValueError(f"Source {source_id} is not in the source register.")
        if source["permission_status"].strip() != "مجاز طبق اعلام کاربر":
            raise ValueError(f"Source {source_id} does not have an approved permission status.")
        if source["access_route"].strip() != "خزش خواندنی":
            raise ValueError(f"Source {source_id} is not approved for crawling.")
        if source["include_in_rag"].strip().lower() != "true":
            raise ValueError(f"Source {source_id} is not a knowledge source.")
        if urlparse(source["url"]).scheme not in ("http", "https"):
            raise ValueError(f"Source {source_id} has an invalid URL.")
        selected_sources.append(source)
    return selected_sources


#==========================
#      Image Download
#==========================
# Download a same-host image with size and type checks, then save it by hash.
def download_image(session, image_url, source):
    source_host = urlparse(source["url"]).hostname
    image_address = urlparse(image_url)
    if image_address.scheme != "https" or image_address.hostname != source_host:
        raise ValueError("Image URL is outside the source's HTTPS host.")

    time.sleep(REQUEST_DELAY_SECONDS)
    with session.get(image_url, timeout=REQUEST_TIMEOUT_SECONDS, allow_redirects=False, stream=True) as response:
        response.raise_for_status()
        if 300 <= response.status_code < 400:
            raise ValueError("Image redirects require manual review.")
        content_type = response_content_type(response)
        if content_type not in IMAGE_TYPES:
            raise ValueError(f"Unsupported image type: {content_type or 'missing'}.")
        content = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            content.extend(chunk)
            if len(content) > MAX_IMAGE_BYTES:
                raise ValueError("Image exceeds the 20 MB size limit.")

    if not content:
        raise ValueError("The image response is empty.")
    digest = hashlib.sha256(content).hexdigest()
    directory = IMAGE_DIRECTORY / source["source_id"]
    directory.mkdir(parents=True, exist_ok=True)
    image_path = directory / (digest + IMAGE_TYPES[content_type])
    image_path.write_bytes(content)
    return {
        "url": image_url,
        "path": str(image_path.relative_to(PROJECT_ROOT)),
        "content_type": content_type,
        "sha256": digest,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }


#==============================
#      Article Retrieval
#==============================
# Fetch an article and extract its text, images, and source metadata.
def fetch_source(session, source):
    response = session.get(
        source["url"], timeout=REQUEST_TIMEOUT_SECONDS, allow_redirects=False
    )
    response.raise_for_status()
    if 300 <= response.status_code < 400:
        raise ValueError("Redirects require a separately registered URL.")
    content_type = response_content_type(response)
    if content_type not in ("text/html", "application/xhtml+xml"):
        raise ValueError(f"Unsupported content type: {content_type or 'missing'}.")

    retrieved_at = datetime.now(timezone.utc).isoformat()
    document = BeautifulSoup(response.content, "html.parser")
    title = document.title.get_text(" ", strip=True) if document.title else None
    canonical = document.find("link", rel="canonical", href=True)
    canonical_url = urljoin(source["url"], canonical["href"]) if canonical else source["url"]
    publisher_tag = document.find("meta", property="og:site_name", content=True)
    published_tag = document.find("meta", property="article:published_time", content=True)
    publisher = publisher_tag["content"].strip() if publisher_tag else None
    published_at = published_tag["content"].strip() if published_tag else None
    # Use the source-specific content selector when the website is known.
    article = document.find("article")
    if urlparse(source["url"]).hostname == "www.estjt.ir":
        article = document.select_one("main#single-page div.content.tbox > div.text")
        heading = document.select_one("main#single-page div.content.tbox header h1")
        if heading:
            title = heading.get_text(" ", strip=True)
    elif urlparse(source["url"]).hostname == "www.tgju.org":
        article = document.select_one(".technical-body")
        heading = document.select_one(".technical-body-title")
        if heading:
            title = heading.get_text(" ", strip=True)
        canonical_url = source["url"]
    if article is None:
        raise ValueError("No supported article content found; page needs manual review.")

    # Remove non-article elements before collecting text and image URLs.
    for element in article.select("script, style, nav, footer, form"):
        element.decompose()
    text = article.get_text("\n", strip=True)
    image_urls = []
    for image in article.find_all("img"):
        image_url = image.get("src")
        if image.get("srcset"):
            image_url = image["srcset"].split(",")[0].strip().split()[0]
        if image_url:
            image_url = urljoin(source["url"], image_url)
            if image_url not in image_urls:
                image_urls.append(image_url)
    if not text and not image_urls:
        raise ValueError("The article has no readable text.")

    # Save article images for later processing, including OCR when needed.
    images = []
    for image_url in image_urls:
        images.append(download_image(session, image_url, source))

    return {
        "source_id": source["source_id"],
        "source_url": source["url"],
        "canonical_url": canonical_url,
        "title": title,
        "publisher": publisher or None,
        "published_at": published_at or None,
        "retrieved_at": retrieved_at,
        "content_type": content_type,
        "content_sha256": hashlib.sha256(response.content).hexdigest(),
        "content_hash_basis": "http_response_body_bytes",
        "text": text or None,
        "images": images,
        "ocr_required": bool(images),
    }


# Crawl selected Estjt articles and save and print each successful result.
def fetch_estjt_articles(session, source):
    failed = False
    articles = fetch_estjt_archive(session, source)
    for article in articles:
        time.sleep(REQUEST_DELAY_SECONDS)
        article_source = dict(source, url=article["url"])
        try:
            result = fetch_source(session, article_source)
            save_result(result)
        except (requests.RequestException, ValueError, OSError) as error:
            print(f"{source['source_id']} {article['url']}: {error}", file=sys.stderr)
            failed = True
            continue
        print(json.dumps(result, ensure_ascii=False))
    return failed


#==============
#      Command-Line Entry Point
#==============
# Parse arguments, validate sources, and choose the appropriate crawler.
def main():
    parser = argparse.ArgumentParser(description="Fetch registered, approved knowledge sources.")
    parser.add_argument("source_ids", nargs="*", help="Source IDs from the source register")
    parser.add_argument("--discover-estjt", type=Path, metavar="HTML_FILE", help="List article links from a saved Estjt archive page")
    parser.add_argument("--tgju-html", type=Path, metavar="HTML_FILE", help="Read a saved, fully loaded TGJU analyses page")
    parser.add_argument("--snapshot-reason", help="Use approved saved results and record why live access failed")
    args = parser.parse_args()

    # Discovery mode lists links from a saved archive without crawling articles.
    if args.discover_estjt:
        if args.source_ids or args.snapshot_reason:
            parser.error("--discover-estjt cannot be combined with source IDs or --snapshot-reason")
        try:
            articles = discover_estjt_articles(args.discover_estjt.read_bytes())
        except (OSError, ValueError) as error:
            print(f"Archive error: {error}", file=sys.stderr)
            return 1
        for article in articles:
            print(json.dumps(article, ensure_ascii=False))
        return 0
    if not args.source_ids:
        parser.error("provide source IDs or --discover-estjt HTML_FILE")
    if args.tgju_html and "S001" not in args.source_ids:
        parser.error("--tgju-html requires S001")
    if args.snapshot_reason is not None and not args.snapshot_reason.strip():
        parser.error("--snapshot-reason must not be empty")
    if args.snapshot_reason and args.tgju_html:
        parser.error("--snapshot-reason cannot be combined with --tgju-html")

    try:
        sources = read_sources(args.source_ids)
    except (OSError, KeyError, ValueError) as error:
        print(f"Source register error: {error}", file=sys.stderr)
        return 1

    if args.snapshot_reason:
        try:
            records = []
            for source in sources:
                records.extend(read_approved_snapshot(source, args.snapshot_reason.strip()))
        except (OSError, KeyError, ValueError) as error:
            print(f"Snapshot error: {error}", file=sys.stderr)
            return 1
        for record in records:
            print(json.dumps(record, ensure_ascii=False))
        return 0

    # Crawl each source and return a failure status if any request fails.
    failed = False
    with requests.Session() as session:
        session.headers.update({"User-Agent": "CurrencyAssistantCrawler/1.0"})
        for index, source in enumerate(sources):
            if index:
                time.sleep(REQUEST_DELAY_SECONDS)
            try:
                if source["source_id"] == "S001":
                    results = fetch_tgju_analyses(source, args.tgju_html)
                    for result in results:
                        save_result(result)
                        print(json.dumps(result, ensure_ascii=False))
                    continue
                if source["source_id"] == "S002":
                    if fetch_estjt_articles(session, source):
                        failed = True
                    continue
                result = fetch_source(session, source)
                save_result(result)
            except (requests.RequestException, ValueError, OSError) as error:
                print(f"{source['source_id']}: {error}", file=sys.stderr)
                failed = True
                continue
            print(json.dumps(result, ensure_ascii=False))
    return 1 if failed else 0


# Run the command-line entry point when this file is executed directly.
if __name__ == "__main__":
    sys.exit(main())
