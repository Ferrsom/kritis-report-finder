import json
import logging
import re
from dataclasses import dataclass

from nltk.stem.snowball import SnowballStemmer

from kritis_finder import db, stage8_summary

log = logging.getLogger("kritis_finder")

PREFIX_MIN_LETTERS = 7
SECTIONS = [("sectors", "sector"), ("incidents", "incident"), ("context", "context")]

german_stemmer = SnowballStemmer("german")
german_stems = {}


@dataclass
class Match:
    category: str
    group: str
    term: str


@dataclass
class Term:
    category: str
    group: str
    term: str
    first_words: list
    patterns: list


def split_into_words(text):
    text = text.lower()
    text = re.sub(r"(\w)['’]s\b", r"\1", text)
    text = text.replace("-", " ")
    return re.findall(r"\w+", text)


def german_stem(word):
    if word not in german_stems:
        german_stems[word] = german_stemmer.stem(word)
    return german_stems[word]


def english_forms(word):
    forms = [word, word + "s", word + "es"]
    if word.endswith("y") and len(word) > 2:
        forms.append(word[:-1] + "ies")
    return forms


def english_patterns(words):
    patterns = [""]
    for word in words:
        longer_patterns = []
        for start in patterns:
            for form in english_forms(word):
                longer_patterns.append(start + " " + form)
        patterns = longer_patterns
    result = []
    for pattern in patterns:
        result.append(pattern + " ")
    return result


class Matcher:
    def __init__(self, keywords, language):
        self.language = language
        self.terms = []
        for section, category in SECTIONS:
            for group, lists in keywords[section].items():
                for term in lists[language]:
                    self.add_term(category, group, str(term))

    def add_term(self, category, group, term):
        words = split_into_words(term)
        if not words:
            return
        if self.language == "de":
            stems = []
            for word in words:
                stems.append(german_stem(word))
            pattern = " " + " ".join(stems) + " "
            if len(words) == 1 and len(term) >= PREFIX_MIN_LETTERS:
                pattern = " " + stems[0]
            patterns = [pattern]
            first_words = [stems[0]]
        else:
            patterns = english_patterns(words)
            first_words = english_forms(words[0])
        self.terms.append(Term(category, group, term, first_words, patterns))

    def prepare_text(self, text):
        words = split_into_words(text)
        if self.language == "de":
            stems = []
            for word in words:
                stems.append(german_stem(word))
            words = stems
        return " " + " ".join(words) + " ", set(words)

    def find(self, text):
        line, words_in_text = self.prepare_text(text)
        matches = []
        for term in self.terms:
            if not self.might_contain(term, words_in_text):
                continue
            for pattern in term.patterns:
                if pattern in line:
                    matches.append(Match(term.category, term.group, term.term))
                    break
        return matches

    def might_contain(self, term, words_in_text):
        if self.language == "de" and not term.patterns[0].endswith(" "):
            return True
        for first_word in term.first_words:
            if first_word in words_in_text:
                return True
        return False


def is_relevant(matches):
    has_sector = False
    has_incident = False
    for match in matches:
        if match.category == "sector":
            has_sector = True
        if match.category == "incident":
            has_incident = True
    return has_sector and has_incident


def evidence(page_numbers, matches):
    sectors = {}
    incident_terms = []
    context = {}
    for match in matches:
        if match.category == "sector":
            if match.group not in sectors:
                sectors[match.group] = []
            sectors[match.group].append(match.term)
        elif match.category == "incident":
            incident_terms.append(match.term)
        else:
            if match.group not in context:
                context[match.group] = []
            context[match.group].append(match.term)
    return {"pages": page_numbers, "sectors": sectors, "incident_terms": sorted(set(incident_terms)),
            "context": context}


def pages_text(pages, page_numbers):
    texts = []
    for number in page_numbers:
        texts.append(pages[number - 1])
    return " ".join(texts)


def matching_windows(matcher, pages):
    windows = []
    for n in range(1, len(pages) + 1):
        window = []
        for number in (n - 1, n, n + 1):
            if 1 <= number <= len(pages):
                window.append(number)
        if is_relevant(matcher.find(pages_text(pages, window))):
            windows.append(window)
    return windows


def merge_windows(windows):
    passages = []
    for window in windows:
        if passages and window[0] <= passages[-1][-1]:
            last = passages[-1]
            for number in window:
                if number not in last:
                    last.append(number)
        else:
            passages.append(list(window))
    return passages


def assess_pages(matcher, pages, is_pdf):
    if not is_pdf:
        matches = matcher.find(pages[0])
        if is_relevant(matches):
            return [evidence(None, matches)]
        return []

    result = []
    for passage in merge_windows(matching_windows(matcher, pages)):
        result.append(evidence(passage, matcher.find(pages_text(pages, passage))))
    return result


def assess_document(matchers, row):
    with open(row["text_path"], encoding="utf-8") as file:
        pages = json.load(file)
    matcher = matchers["en"]
    if row["language"] == "de":
        matcher = matchers["de"]
    return assess_pages(matcher, pages, row["file_path"].endswith(".pdf"))


def run(state):
    matchers = {"de": Matcher(state.config.keywords, "de"), "en": Matcher(state.config.keywords, "en")}
    counts = {"relevant": 0, "not relevant": 0, "unreadable": 0}
    documents = db.documents_with_status(state.connection, "extracted")
    for number, row in enumerate(documents, start=1):
        stage8_summary.progress(number, len(documents), "documents")
        try:
            passages = assess_document(matchers, row)
        except Exception as error:
            log.warning("06 assess %s: could not check the text (%s)", row["url"], error)
            db.mark_failed(state.connection, row["id"], "unreadable", state.run_id)
            counts["unreadable"] += 1
            continue
        if passages:
            status = "relevant"
            counts["relevant"] += 1
        else:
            status = "not_relevant"
            counts["not relevant"] += 1
        db.save_assessment(state.connection, row["id"], status, json.dumps(passages, ensure_ascii=False),
                           state.config.keyword_fingerprint)
        log.info("06 assess %s %s (%d passages)", row["url"], status, len(passages))
    state.counts["relevant"] = counts["relevant"]
    return counts
