import pytest

from kritis_finder.stage5_extract import pdf_pages, web_text
from kritis_finder.stage6_assess import Matcher, assess_pages
from tests.fixtures.examples import EXAMPLES, PDFS
from tests.helpers import make_config


@pytest.fixture(scope="module")
def matchers(tmp_path_factory):
    config = make_config(tmp_path_factory.mktemp("assess"), sources=[])
    matchers_by_language = {}
    for language in ("de", "en"):
        matchers_by_language[language] = Matcher(config.keywords, language)
    return matchers_by_language


def found_terms(matcher, text):
    found = {"sector": {}, "incident": {}, "context": {}}
    for match in matcher.find(text):
        groups = found[match.category]
        if match.group not in groups:
            groups[match.group] = set()
        groups[match.group].add(match.term)
    return found


def relevant(matcher, text):
    return bool(assess_pages(matcher, [text], is_pdf=False))


def test_german_prefix_rule(matchers):
    found = found_terms(matchers["de"], "Der Wasserwerksbetreiber meldete einen Cyberangriff.")
    assert "Wasserwerk" in found["sector"]["water"]


def test_german_stems_and_plurals(matchers):
    assert relevant(matchers["de"], "Hackerangriffe auf mehrere Krankenhäuser in Bayern.")


def test_german_phrase_must_be_adjacent_and_in_order(matchers):
    assert "Daten abgeflossen" in found_terms(matchers["de"], "Bei dem Vorfall sind Daten abgeflossen.")["incident"]["cyber"]
    found = found_terms(matchers["de"], "Abgeflossen sind keine Daten.")["incident"].get("cyber", set())
    assert "Daten abgeflossen" not in found


def test_verwaltungsrat_trap(matchers):
    assert "government" not in found_terms(matchers["de"], "Der Verwaltungsrat tagte am Montag.")["sector"]


def test_english_whole_words_only(matchers):
    assert "health" not in found_terms(matchers["en"], "The hospitality industry grew.")["sector"]


def test_english_plural_on_every_word(matchers):
    found = found_terms(matchers["en"], "Two attacks on water utilities were reported.")
    assert "attack on" in found["incident"]["cyber"]
    assert found["sector"].get("water")


def test_severity_word_alone_is_not_relevant(matchers):
    assert not relevant(matchers["en"], "The hospital reported a severe, critical staff shortage.")


def test_sector_and_incident_is_relevant(matchers):
    assert relevant(matchers["en"], "A ransomware attack hit the hospital on Monday.")


def test_context_never_decides(matchers):
    assert not relevant(matchers["en"], "The SCADA vendor warned about phishing.")


def test_actor_counts_as_incident(matchers):
    found = found_terms(matchers["en"], "Sandworm targets Polish energy companies with phishing emails in espionage campaign")
    assert found["sector"].get("energy") and found["incident"].get("actor")
    assert found["context"].get("methods") and found["context"].get("motives")


@pytest.fixture(scope="module")
def abw_passages(matchers):
    pages, _ = pdf_pages(PDFS / "Internal_Security_Agency__ABW__2024-2025__Selected_actvities.pdf")
    return assess_pages(matchers["en"], pages, is_pdf=True)


def test_abw_waterworks_pages_found(abw_passages):
    page_numbers = set()
    for passage in abw_passages:
        for page in passage["pages"]:
            page_numbers.add(page)
    assert {36, 37} <= page_numbers
    water = passages_with_page(abw_passages, 36)[0]
    assert "water" in water["sectors"]


def passages_with_page(passages, page):
    with_page = []
    for passage in passages:
        if page in passage["pages"]:
            with_page.append(passage)
    return with_page


def test_abw_railway_sabotage_page_19(abw_passages):
    passage = passages_with_page(abw_passages, 19)[0]
    assert "transport" in passage["sectors"] and "sabotage" in passage["incident_terms"]


def test_radiflow_page_1_alone_is_relevant(matchers):
    pages, _ = pdf_pages(PDFS / "Radiflow-Transportation-Use-Case-Jan22-1.pdf")
    assert assess_pages(matchers["en"], pages[:1], is_pdf=True)


def test_overlapping_windows_are_one_passage(matchers):
    pages = ["intro", "The water utility", "was hit by ransomware", "unrelated", "unrelated", "unrelated", "x"]
    passages = assess_pages(matchers["en"], pages, is_pdf=True)
    page_lists = []
    for passage in passages:
        page_lists.append(passage["pages"])
    assert page_lists == [[1, 2, 3, 4]]


@pytest.mark.parametrize("url", list(EXAMPLES)[5:15])
def test_readable_example_pages_are_relevant(matchers, url):
    text, _, _ = web_text(EXAMPLES[url][2].read_text(encoding="utf-8"))
    assert relevant(matchers["en"], text)


def test_ganttproject_stays_not_relevant(matchers):
    text, _, _ = web_text(EXAMPLES["https://www.ganttproject.biz/"][2].read_text(encoding="utf-8"))
    assert not relevant(matchers["en"], text)


def test_term_split_by_a_page_break(matchers):
    pages = ["The hospital was hit by a ransomware", "attack last week."]
    found = assess_pages(matchers["en"], pages, is_pdf=True)
    assert "ransomware attack" in found[0]["incident_terms"]


@pytest.mark.parametrize("text", [
    "October 2026: A series of suspected AI-assisted cyberattacks targeting 16 South Korean financial "
    "institutions exposed approximately 100,000 customer records.",
    "September 2026: Air Traffic and Navigation Services (ATNS), a state-owned company based in South Africa, "
    "reportedly discovered ransomware-linked malware in its operational technology (OT) networks. ATNS is "
    "responsible for air traffic operations and weather control in 10% of the global airspace.",
    "September 2026: The Tokyo metro reported that an unauthorized third party had accessed the email addresses "
    "of up to 59,000 passengers subscribed to the Metpo loyalty program.",
    "September 2026: Singapore telecommunications company SIMBA reported a data breach affecting 23,549 customers.",
    "Manchester, London Stansted and East Midlands airports have been hit by a cyber-attack in which hackers "
    "accessed the data of about 8.7 million customers.",
    "In 2025, security breaches were reported at water treatment plants in the following towns: "
    "Jabłonna Lacka, Szczytno, Małdyty, Tolkmicko and Sierakowo.",
])
def test_known_misses_are_found(matchers, text):
    assert relevant(matchers["en"], text)


def test_minnesota_is_water_not_transport(matchers):
    found = found_terms(matchers["en"], 'A "coordinated cyberattack" targeted more than 30 municipal water systems; '
                                "the water tower in Plymouth was drained.")
    assert "water" in found["sector"] and "transport" not in found["sector"]


@pytest.mark.parametrize("language, text, not_sector", [
    ("de", "Angreifer können über die UEFI-Lücke Schadcode einschleusen.", "transport"),
    ("de", "Eine Lücke in Routern von AVM erlaubt Angriffe.", "it_telecom"),
    ("en", "Attackers exploited a router flaw on a network switch.", "it_telecom"),
    ("en", "The airport advice was refined after reporting by the press.", "energy"),
    ("en", "The airport advice was refined after reporting by the press.", "media_culture"),
    ("en", "A supply chain attack hit the software vendor.", "food"),
    ("de", "Die Angreifer senden Phishing-Mails an Mitarbeiter.", "media_culture"),
    ("en", "The company told a newspaper the hack was contained.", "media_culture"),
    ("en", "Police are investigating the ransomware attack on the retailer.", "government"),
    ("en", "Malware spread through a USB port on the laptop.", "transport"),
])
def test_known_wrong_matches_stay_out(matchers, language, text, not_sector):
    assert not_sector not in found_terms(matchers[language], text)["sector"]


@pytest.mark.parametrize("language, text", [
    ("en", "The hospital treated patients during a virus outbreak."),
    ("de", "Das Krankenhaus war für eine Stellungnahme nicht erreichbar."),
    ("de", "Im Wasserwerk wurde eine Sicherheitslücke gefunden und geschlossen."),
    ("en", "A critical vulnerability was found in software used by power plants."),
    ("en", "The hospital reported a severe, critical staff shortage."),
])
def test_no_incident_no_finding(matchers, language, text):
    assert not relevant(matchers[language], text)


@pytest.mark.parametrize("text", [
    "Die Stadtwerke Schwerte wurden Opfer eines Hackerangriffs.",
    "Nach dem Cyberangriff musste das Klinikum die Notaufnahme abmelden.",
    "Unbekannte haben einen Brandanschlag auf ein Umspannwerk in Berlin verübt.",
    "Bei dem Angriff auf die Kreisverwaltung sind Daten abgeflossen.",
    "Die Deutsche Bahn meldet Sabotage: Kabel wurden durchtrennt.",
    "Der Wasserversorger bestätigte einen Ransomware-Angriff auf seine IT.",
])
def test_german_incident_sentences(matchers, text):
    assert relevant(matchers["de"], text)


@pytest.mark.xfail(strict=True, reason="known limit: the keyword rule can't tell advice from an attack")
def test_prevention_only_sentence(matchers):
    assert not relevant(matchers["en"], "The hospital offers ransomware training to improve preparedness.")


@pytest.mark.parametrize("language, text", [
    ("en", "A malicious npm library compromised thousands of developer machines."),
    ("en", "The malware hides in a password-protected ZIP archive."),
    ("en", "A banking trojan was found in the Google Play store."),
    ("en", "Attackers planted a logic bomb in the build server."),
    ("en", "CISA, a federal agency, warned that the flaw is actively exploited."),
    ("en", "Hackers breached the Subway sandwich chain's loyalty app."),
    ("en", "The stalkerware app tracks GPS location and steals messages via malware."),
    ("en", "Keep offline backups so that ransomware cannot encrypt them."),
    ("de", "Angreifer kompromittierten die CI/CD-Pipeline des Softwareherstellers."),
    ("de", "Eine Schadsoftware steckte in einer populären Python-Bibliothek."),
    ("de", "Wie die Redaktion erfuhr, wurde der Hacker festgenommen."),
    ("de", "Wie die Nachrichtenagentur dpa berichtet, gab es einen Luftangriff."),
])
def test_it_news_words_do_not_make_a_finding(matchers, language, text):
    assert not relevant(matchers[language], text)


@pytest.mark.parametrize("text", [
    "Canada detected suspected AI-enabled intrusions in the federal government's networks.",
    "The UK is investigating a suspected cyberattack on the pensions department.",
    "Attackers compromised the city library's public computers in a ransomware attack.",
    "The Air Traffic Management system was hit by a cyberattack.",
])
def test_victims_still_found_after_the_rework(matchers, text):
    assert relevant(matchers["en"], text)


@pytest.mark.parametrize("language, text", [
    ("en", "The government was hit by a ransomware attack."),
    ("de", "Die Behörden wurden Opfer eines Cyberangriffs."),
    ("de", "Die Bundesregierung meldet einen Hackerangriff auf ihr Netz."),
])
def test_broad_government_words_kept_on_purpose(matchers, language, text):
    assert relevant(matchers[language], text)


def test_a_broken_document_does_not_stop_the_stage(tmp_path):
    import json as json_module
    from kritis_finder import stage6_assess
    from kritis_finder.models import Candidate
    from kritis_finder.stage2_register import register
    from tests.helpers import make_state

    state = make_state(make_config(tmp_path, sources=[]))
    good_text = tmp_path / "2.text.json"
    good_text.write_text(json_module.dumps(["A ransomware attack hit the hospital."]), encoding="utf-8")
    register(state, Candidate("https://example.org/missing", "source:x", "en"))
    register(state, Candidate("https://example.org/good", "source:x", "en"))
    state.connection.execute("UPDATE documents SET status = 'extracted', file_path = ?, text_path = ? WHERE id = 1",
                             (str(tmp_path / "1.html"), str(tmp_path / "does-not-exist.text.json")))
    state.connection.execute("UPDATE documents SET status = 'extracted', file_path = ?, text_path = ? WHERE id = 2",
                             (str(tmp_path / "2.html"), str(good_text)))
    counts = stage6_assess.run(state)
    assert counts == {"relevant": 1, "not relevant": 0, "unreadable": 1}
    rows = state.connection.execute("SELECT status, reason FROM documents ORDER BY id").fetchall()
    assert tuple(rows[0]) == ("failed", "unreadable")
    assert rows[1]["status"] == "relevant"


@pytest.mark.parametrize("text", [
    "Der Cyber-Angriff traf das Wasserwerk.",
    "Die Cyber-Angriffe legten mehrere Stadtwerke tagelang lahm.",
    "Beim Daten-Leck im Klinikum wurden Patientendaten veröffentlicht.",
    "Die Bundesregierung spricht von Cyber-Spionage gegen den Energieversorger.",
    "Mehrere Drohnen-Sichtungen über dem Flughafen legten den Betrieb lahm.",
])
def test_german_hyphen_spellings(matchers, text):
    assert relevant(matchers["de"], text)
