import json
import pickle
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from loguru import logger
from requests.adapters import HTTPAdapter
from urlextract import URLExtract

INPUT_FILE = Path('messages_to_parse.dat')
LOG_DIR = Path("logs")
MAX_WORKERS = 25
TIMEOUT = 4
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36'}

def setup_logging():
    LOG_DIR.mkdir(exist_ok=True)
    logger.remove()

    logger.add(
        sys.stderr,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{message}</cyan>",
        level="INFO"
    )

    logger.add(
        LOG_DIR / "checker_{time}.log",
        rotation="5 minutes",
        retention="20 minutes",
        level="DEBUG",
        encoding="utf-8"
    )


def create_session(workers: int) -> requests.Session:
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=workers, pool_maxsize=workers)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(HEADERS)
    return session


def load_messages(filepath: Path) -> str:
    if not filepath.exists():
        logger.error(f"File {filepath} not found!")
        sys.exit(1)

    try:
        with open(filepath, 'rb') as f:
            data = pickle.load(f)

        full_text = "\n".join(str(msg) for msg in data)
        logger.info(f"Loaded {len(data)} messages. Text size: {len(full_text)} chars.")
        return full_text
    except Exception as e:
        logger.critical(f"Pickle load error: {e}")
        sys.exit(1)


def check_url(session: requests.Session, url: str) -> tuple[str, int, str]:
    target_url = url
    if not target_url.startswith(('http://', 'https://')):
        target_url = 'http://' + target_url

    try:
        response = session.head(target_url, allow_redirects=True, timeout=TIMEOUT)

        status_code = response.status_code
        final_url = response.url
        logger.debug(f"Checked: {url} -> {status_code}")

    except requests.RequestException as e:
        logger.warning(f"Failed: {url} | Error: {e}")
        status_code = 0
        final_url = url

    return url, status_code, final_url


def main():
    start_time = time.perf_counter()
    setup_logging()
    logger.info("Starting URL Checker...")

    text_all = load_messages(INPUT_FILE)

    extractor = URLExtract()
    urls = extractor.find_urls(text_all)
    unique_urls = list(set(urls))

    logger.info(f"Unique URLs found: {len(unique_urls)}")

    orig_statuses: dict[str, int] = {}
    unshortened: dict[str, str] = {}

    session = create_session(MAX_WORKERS)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(check_url, session, url) for url in unique_urls]

        for i, future in enumerate(as_completed(futures), 1):
            try:
                url, status, final_url = future.result()
                orig_statuses[url] = status
                unshortened[url] = final_url

                if i % 10 == 0:
                    logger.info(f"Processed {i}/{len(unique_urls)} URLs...")

            except Exception as exc:
                logger.exception(f"Thread exception: {exc}")

    with open('orig_statuses.json', 'w', encoding='utf-8') as f:
        json.dump(orig_statuses, f, ensure_ascii=False, indent=4)
    with open('unshortened_urls.json', 'w', encoding='utf-8') as f:
        json.dump(unshortened, f, ensure_ascii=False, indent=4)
    logger.info("Results saved to orig_statuses.json and unshortened_urls.json")

    elapsed_time = time.perf_counter() - start_time

    logger.success(f"Work finished! Elapsed time: {elapsed_time:.2f} seconds.")


if __name__ == "__main__":
    main()