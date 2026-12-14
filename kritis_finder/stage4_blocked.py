import logging
from urllib.parse import urlsplit

import requests

from kritis_finder import browser, db
from kritis_finder.stage3_download import USER_AGENT, blocked_reason

log = logging.getLogger("kritis_finder")

ask = input
PROMPT = "    Enter = the page is visible now, s = skip, x = never try again: "


def blocked_documents(connection):
    return connection.execute(
        "SELECT * FROM documents WHERE status = 'pending' "
        "AND reason IN ('blocked', 'consent', 'captcha', 'paywall') ORDER BY id").fetchall()


def is_pdf_link(row, driver):
    if urlsplit(row["url"]).path.lower().endswith(".pdf"):
        return True
    address_without_parameters = driver.current_url.lower().split("?")[0]
    return address_without_parameters.endswith(".pdf")


def download_pdf_with_firefox_cookies(driver, url, settings):
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    for cookie in driver.get_cookies():
        session.cookies.set(cookie["name"], cookie["value"], domain=cookie.get("domain"))
    address = url
    if driver.current_url:
        address = driver.current_url
    try:
        response = session.get(address, timeout=settings.timeout_seconds)
    except requests.RequestException:
        return None
    if response.content.startswith(b"%PDF"):
        return response.content
    return None


def save_file(state, row, suffix, content):
    path = state.temp_dir / (str(row["id"]) + suffix)
    path.write_bytes(content)
    db.mark_retrieved(state.connection, row["id"], path)


def save_if_accessible(row, driver, state):
    if is_pdf_link(row, driver):
        content = download_pdf_with_firefox_cookies(driver, row["url"], state.config.settings)
        if content is None:
            return "no PDF"
        save_file(state, row, ".pdf", content)
        return None
    html = driver.page_source
    reason = blocked_reason(html, driver.current_url)
    if reason is not None:
        return reason
    save_file(state, row, ".html", html.encode("utf-8"))
    return None


def save_without_check(row, driver, state):
    if save_if_accessible(row, driver, state) is None:
        return True
    if is_pdf_link(row, driver):
        return False
    save_file(state, row, ".html", driver.page_source.encode("utf-8"))
    return True


def read_answer():
    while True:
        try:
            text = ask(PROMPT).strip().lower()
        except EOFError:
            return "stop"
        if text == "" or text == "s" or text == "x":
            return text
        print("    please press Enter, or type s or x")


def ask_person(row, driver, state):
    browser.alert(driver)
    print("    get past it in Firefox (cookies, CAPTCHA), then press Enter")
    asked_again = False
    while True:
        answer = read_answer()
        if answer != "":
            return answer
        if asked_again:
            if save_without_check(row, driver, state):
                return "saved"
            print("    the PDF could not be downloaded as a file; s = skip, x = never try again")
            continue
        why_not = save_if_accessible(row, driver, state)
        if why_not is None:
            return "saved"
        asked_again = True
        print("    this still looks like a " + why_not + " page. If Firefox shows the real page, "
              "press Enter again to save it; otherwise s / x")


def open_page(driver, url):
    try:
        driver.get(url)
    except Exception as error:
        log.info("04 blocked %s: page load %s", url, error.__class__.__name__)


def handle_blocked_page(row, driver, state):
    open_page(driver, row["url"])
    if save_if_accessible(row, driver, state) is None:
        print("    not blocked in Firefox: saved")
        return "saved automatically"
    return ask_person(row, driver, state)


def save_outcome(state, row, outcome, counts):
    log.info("04 blocked %s: %s", row["url"], outcome)
    if outcome == "saved automatically" or outcome == "saved":
        counts[outcome] += 1
    elif outcome == "x":
        db.mark_failed(state.connection, row["id"], "no_access", state.run_id)
        counts["never again"] += 1
    else:
        db.set_retries(state.connection, row["id"], row["retries"] + 1)
        counts["skipped"] += 1


def run(state):
    counts = {"saved automatically": 0, "saved": 0, "skipped": 0, "never again": 0}
    rows = blocked_documents(state.connection)
    if not rows:
        return counts

    state.temp_dir.mkdir(parents=True, exist_ok=True)
    print("\nBlocked pages: " + str(len(rows)) + " to check in Firefox")
    driver = browser.start(state.config.settings, state.config.project_dir)
    try:
        for number, row in enumerate(rows, start=1):
            print("[" + str(number) + "/" + str(len(rows)) + "] " + row["url"] + "  (" + row["reason"] + ")")
            outcome = handle_blocked_page(row, driver, state)
            save_outcome(state, row, outcome, counts)
            if outcome == "stop":
                print("    no input possible: the remaining pages stay pending")
                counts["skipped"] += len(rows) - number
                break
    finally:
        browser.stop(driver)
    return counts
