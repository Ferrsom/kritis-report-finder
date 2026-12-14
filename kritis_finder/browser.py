import logging
import platform
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

log = logging.getLogger("kritis_finder")

DRIVER_HELP = ("geckodriver not found. Download geckodriver-...-win64.zip from "
               "https://github.com/mozilla/geckodriver/releases and put geckodriver.exe into {folder}")


def geckodriver_path(project_dir):
    name = "geckodriver"
    if platform.system() == "Windows":
        name = "geckodriver.exe"
    return Path(project_dir) / "data" / "drivers" / name


def start(settings, project_dir):
    settings.browser_profile.mkdir(parents=True, exist_ok=True)
    options = Options()
    options.add_argument("-profile")
    options.add_argument(str(settings.browser_profile))
    driver_file = geckodriver_path(project_dir)
    if driver_file.is_file():
        service = Service(executable_path=str(driver_file))
    elif platform.system() == "Windows":
        raise RuntimeError(DRIVER_HELP.format(folder=driver_file.parent))
    else:
        service = Service()
    driver = webdriver.Firefox(options=options, service=service)
    driver.set_page_load_timeout(settings.timeout_seconds * 2)
    log.info("Firefox %s started", driver.capabilities.get("browserVersion"))
    return driver


def alert(driver=None):
    try:
        import winsound
        winsound.Beep(880, 200)
        winsound.Beep(1175, 300)
    except (ImportError, RuntimeError):
        print("\a", end="", flush=True)
    if driver is not None:
        try:
            driver.minimize_window()
            driver.maximize_window()
        except Exception:
            pass


def stop(driver):
    try:
        driver.quit()
    except Exception:
        pass
