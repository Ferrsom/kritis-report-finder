from pathlib import Path

FIXTURES = Path(__file__).resolve().parent
PDFS = FIXTURES / "example_pdfs"
PAGES = FIXTURES / "example_pages"


def page(capture):
    return PAGES / capture


EXAMPLES = {
    "https://www.abw.gov.pl/download/24/4877/InternalSecurityAgencyABW2024-2025Selectedactvities.pdf":
        (200, "application/pdf", PDFS / "Internal_Security_Agency__ABW__2024-2025__Selected_actvities.pdf", None),
    "https://www.cutr.usf.edu/wp-content/uploads/2026/05/008_CUTRawd_Cybersecurity_JGodfrey_0426.pdf":
        (200, "application/pdf", PDFS / "008_CUTRawd_Cybersecurity_JGodfrey_0426.pdf", None),
    "https://www.eurocontrol.int/sites/default/files/2021-12/eurocontrol-atm-cybersecurity-report.pdf":
        (200, "application/pdf", PDFS / "eurocontrol-atm-cybersecurity-report.pdf", None),
    "https://www.dsci.in/ccoe/storage/whitepapers/Advisory-for-hospitals.pdf":
        (200, "application/pdf", PDFS / "Advisory-for-hospitals.pdf", None),
    "https://www.radiflow.com/wp-content/uploads/Radiflow-Transportation-Use-Case-Jan22-1.pdf":
        (200, "application/pdf", PDFS / "Radiflow-Transportation-Use-Case-Jan22-1.pdf", None),

    "https://en.wikipedia.org/wiki/2026_Minnesota_water_system_cyberattack":
        (200, "text/html", page("f2dee1ecd9f4-browser.html"), None),
    "https://industrialcyber.co/threats-attacks/booba-ransomware-spreads-from-us-water-treatment-plant-to-local-government-network-exposing-it-ot-network-security-gap/":
        (200, "text/html", page("296e62342658-browser.html"), None),
    "https://www.cm-alliance.com/cyber-insights-on-the-heathrow-and-european-airports-attack":
        (200, "text/html", page("69206fc9fd9e-http.html"), None),
    "https://www.cm-alliance.com/cybersecurity-blog/european-airports-cyber-attack-enisa-confirms-third-party-ransomware":
        (200, "text/html", page("cbf4c6f1764d-http.html"), None),
    "https://www.occrp.org/en/news/experts-warn-of-rising-cyber-threats-to-europes-infrastructure":
        (200, "text/html", page("7e5d450f972d-browser.html"), None),
    "https://industrialcyber.co/medical/health-management-academy-details-hospital-cyberattacks-leading-to-care-disruption-and-prolonged-system-outages/":
        (200, "text/html", page("6ac4918b4ea4-browser.html"), None),
    "https://www.rfi.fr/en/france/20261123-major-cyberattack-hits-it-systems-at-guadeloupe-university-hospital":
        (200, "text/html", page("95b1975013a0-browser.html"), None),
    "https://www.csis.org/programs/strategic-technologies-program/significant-cyber-incidents":
        (200, "text/html", page("f61201f5e83e-browser.html"), None),
    "https://www.bbc.com/news/articles/c6eq49zyx7p4o":
        (200, "text/html", page("c93c0397c064-http.html"), None),
    "https://www.theguardian.com/business/2026/aug/27/uk-airports-operator-cyber-attack-customer-data-accessed":
        (200, "text/html", page("2c89562c6c41-http.html"), None),
    "https://www.ganttproject.biz/":
        (200, "text/html", page("16edad42c9b0-browser.html"), None),

    "https://www.key.aero/article/cyber-attack-causes-major-disruption-european-airports":
        (200, "text/html", page("3a1ac0f6c73e-browser.html"), None),
    "https://www.sciencedirect.com/science/article/pii/S2950386825000103":
        (403, "text/html", page("9db6beb1410d-http.html"), None),
    "https://www.bmj.com/content/385/bmj.q1389":
        (200, "text/html", page("3418a6496556-browser.html"), None),
    "https://www.golem.de/news/it-sicherheit-hackerangriff-auf-berliner-senatsverwaltungen-2608-212020.html":
        (200, "text/html", page("5d6bea99ca3d-http.html"),
         "https://www.golem.de/sonstiges/zustimmung/auswahl.html"),
}


def relevant_urls():
    urls = []
    for url, answer in EXAMPLES.items():
        status, content_type, path, final_url = answer
        if path and path.parent == PDFS:
            urls.append(url)
    return urls + list(EXAMPLES)[5:15]


RELEVANT = relevant_urls()
NOT_RELEVANT = ["https://www.ganttproject.biz/"]
PENDING = {
    "https://www.key.aero/article/cyber-attack-causes-major-disruption-european-airports": "paywall",
    "https://www.sciencedirect.com/science/article/pii/S2950386825000103": "blocked",
    "https://www.bmj.com/content/385/bmj.q1389": "consent",
    "https://www.golem.de/news/it-sicherheit-hackerangriff-auf-berliner-senatsverwaltungen-2608-212020.html": "consent",
}
GOLEM_ARTICLE = page("5d6bea99ca3d-browser.html")


def fake_http_get(url, timeout, max_bytes):
    from kritis_finder.stage3_download import Fetched
    if url not in EXAMPLES:
        return Fetched(404, url, "text/html", b"not found")
    status, content_type, path, final_url = EXAMPLES[url]
    content = b""
    if path:
        content = path.read_bytes()
    if final_url is None:
        final_url = url
    return Fetched(status, final_url, content_type, content, too_large=len(content) > max_bytes)
