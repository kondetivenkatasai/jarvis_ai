from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

logger = logging.getLogger("jarvis.language.multilingual")


class LanguageType(StrEnum):
    ENGLISH = "english"
    TELUGU_SCRIPT = "telugu_script"
    TENGLISH = "tenglish"
    MIXED = "mixed"


@dataclass
class CanonicalTask:
    raw_text: str
    canonical_command: str
    detected_language: str
    primary_intent: str
    target: str | None = None
    mode: str | None = None
    clauses: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_text": self.raw_text,
            "canonical_command": self.canonical_command,
            "detected_language": self.detected_language,
            "primary_intent": self.primary_intent,
            "target": self.target,
            "mode": self.mode,
            "clauses": self.clauses,
        }


# Dictionary mapping Telugu Script words to standard transliterations / English equivalents
TELUGU_SCRIPT_MAP: dict[str, str] = {
    "క్యాలిక్యులేటర్": "calculator",
    "క్యాల్యులేటర్": "calculator",
    "యూట్యూబ్": "youtube",
    "యుట్యూబ్": "youtube",
    "గిట్‌హబ్": "github",
    "గిట్ హబ్": "github",
    "గూగుల్": "google",
    "పైథాన్": "python",
    "స్పాటిఫై": "spotify",
    "వాట్సాప్": "whatsapp",
    "ఇన్‌స్టాగ్రామ్": "instagram",
    "ఓపెన్": "open",
    "తేరువు": "open",
    "సెర్చ్": "search",
    "వెతుకు": "search",
    "క్రియేట్": "create",
    "రన్": "run",
    "చెక్": "check",
    "తనిఖీ": "check",
    "గుర్తుపెట్టుకో": "remember",
    "జ్ఞాపకముంచుకో": "remember",
    "చెప్పు": "tell me",
    "చూపించు": "show",
    "డిలీట్": "delete",
    "క్లోజ్": "close",
    "క్లిక్": "click",
    "నా": "my",
    "నేను": "I",
    "అనే": "called",
    "బ్రౌజర్ లో": "in browser",
    "బ్రౌజర్లో": "in browser",
    "మొదటి": "first",
    "ఫస్ట్": "first",
    "రెండవ": "second",
    "సెకండ్": "second",
    "మూడవ": "third",
    "థర్డ్": "third",
    "పాటలు": "songs",
    "ప్రాజెక్ట్": "project",
    "వర్షన్": "version",
    "టెస్ట్స్": "tests",
    "చెయ్యి": "",
    "చేయి": "",
    "చేయండి": "",
    "చెయ్యండి": "",
    "చేసి": "and",
    "చేసే": "and",
}

# Tenglish verb markers and suffixes mapped to English actions
TENGLISH_VERB_PATTERNS: list[tuple[str, str]] = [
    (r"\b(open\s+cheyyi|open\s+chey|open\s+cheyyandi|open\s+teruvu)\b", "open"),
    (r"\b(search\s+cheyyi|search\s+chey|search\s+cheyyandi|find\s+cheyyi|find\s+chey)\b", "search"),
    (r"\b(create\s+cheyyi|create\s+chey|make\s+cheyyi)\b", "create"),
    (r"\b(run\s+cheyyi|run\s+chey|execute\s+cheyyi)\b", "run"),
    (r"\b(check\s+cheyyi|check\s+chey|test\s+cheyyi)\b", "check"),
    (r"\b(remember\s+cheyyi|gurthupettuko|gurthupettukondi|gurthupettukova)\b", "remember"),
    (r"\b(gurthukundhi|cheppu|cheppandi|tell\s+me)\b", "tell me"),
    (r"\b(choopinchu|choopi|show\s+cheyyi)\b", "show"),
    (r"\b(delete\s+cheyyi|remove\s+cheyyi|teeseyyi)\b", "delete"),
    (r"\b(close\s+cheyyi|close\s+chey|mooseyyi)\b", "close"),
    (r"\b(click\s+cheyyi|click\s+chey|press\s+cheyyi)\b", "click"),
    (r"\b(inspect\s+cheyyi|inspect\s+chey)\b", "inspect"),
]

TENGLISH_PARTICLES: list[tuple[str, str]] = [
    (r"\b(ane|anabade)\b", "called"),
    (r"\b(naa|na)\b", "my"),
    (r"\b(nenu|nenu\s+aite)\b", "I"),
    (r"\b(browser\s+lo|browserlo)\b", "in browser"),
    (r"\b(desktop\s+lo|desktoplo)\b", "on desktop"),
    (r"\b(gurinchi)\b", "about"),
    (r"\b(ani)\b", "that"),
    (r"\b(prefer\s+chestanu|prefer\s+chestha)\b", "prefer"),
    (r"\b(first\s+result|1st\s+result|modalati\s+result)\b", "first result"),
    (r"\b(second\s+result|2nd\s+result|rendava\s+result)\b", "second result"),
    (r"\b(third\s+result|3rd\s+result|moodava\s+result)\b", "third result"),
]


class MultilingualProcessor:
    """General multilingual natural language processing and intent normalization engine for Jarvis.

    Supports English, Telugu script, Tenglish (transliterated Telugu), and mixed speech.
    """

    def detect_language(self, text: str) -> str:
        """Detect language type (english, telugu_script, tenglish, or mixed)."""
        if not text or not isinstance(text, str):
            return LanguageType.ENGLISH

        has_telugu_script = bool(re.search(r"[\u0C00-\u0C7F]", text))
        has_english_words = bool(re.search(r"\b[a-zA-Z]+\b", text))

        tenglish_markers = [
            "cheyyi", "chey", "cheyyandi", "chesi", "chese", "gurthupettuko",
            "choopinchu", "cheppu", "ivvu", "teesuko", "ane", "naa", "nenu",
            "gurinchi", "prefer chestanu", "ani", "lo", "ki", "kosam"
        ]
        has_tenglish = any(re.search(r"\b" + re.escape(m) + r"\b", text, re.IGNORECASE) for m in tenglish_markers)

        if has_telugu_script and has_english_words:
            return LanguageType.MIXED
        if has_telugu_script:
            return LanguageType.TELUGU_SCRIPT
        if has_tenglish and has_english_words:
            return LanguageType.MIXED
        if has_tenglish:
            return LanguageType.TENGLISH
        return LanguageType.ENGLISH

    def _normalize_telugu_script(self, text: str) -> str:
        """Transliterate Telugu script terms into standard English/Latin terms."""
        res = text
        for tel_word, eng_word in TELUGU_SCRIPT_MAP.items():
            res = res.replace(tel_word, eng_word)
        return res

    def _normalize_single_clause(self, clause: str) -> str:
        """Normalize a single Telugu/Tenglish clause into a canonical English phrase."""
        cl = clause.strip()
        cl = self._normalize_telugu_script(cl)

        # Strip standalone Telugu verb markers in Telugu script or Latin script
        telugu_verb_marker_pattern = r"(?i)\b(చెయ్యి|చేయి|చేయండి|చెయ్యండి|చెయ్యు|చేయు|చూసి|చూపి|చూపించు|cheyyi|chey|cheyyandi|cheyandi|chusi)\b"
        cl = re.sub(telugu_verb_marker_pattern, "", cl).strip()
        cl_low = cl.lower()

        # Handle "Projects ane folder create" / "Projects called folder create" -> "create a folder called Projects"
        m_folder = re.search(r"([a-zA-Z0-9_\-\.]+)\s+(?:ane|called|అనే)\s+(?:folder|directory)\s*(?:create|make)?", cl, re.IGNORECASE)
        if m_folder:
            foldername = m_folder.group(1).strip()
            return f"create a folder called {foldername}"

        # Handle "nenu X prefer chestanu ani gurthupettuko" / "I X prefer that remember" -> "Remember that I prefer X"
        m_mem = re.search(r"(?:nenu|I|నేను)\s+(.+?)\s+(?:prefer|prefer\s+chestanu|ఇష్టపడతాను)\s+(?:ani|that|అని)\s*(?:gurthupettuko|remember|గుర్తుపెట్టుకో)?", cl, re.IGNORECASE)
        if m_mem:
            pref = m_mem.group(1).strip()
            return f"Remember that I prefer {pref}"

        # Handle "naa preference gurthupettuko" -> "remember my preference"
        m_mem2 = re.search(r"(?:naa|na|my|నా)\s+(.+?)\s+(?:gurthupettuko|remember|గుర్తుపెట్టుకో)", cl, re.IGNORECASE)
        if m_mem2:
            pref2 = m_mem2.group(1).strip()
            return f"Remember my {pref2}"

        # Handle "naa gurinchi em gurthukundhi" -> "what do you remember about me"
        if any(kw in cl_low for kw in ("naa gurinchi", "na gurinchi", "నా గురించి")) and any(kw in cl_low for kw in ("gurthu", "cheppu", "గుర్తు")):
            return "what do you remember about me"

        # Handle "naa Python version check" / "my Python version check" -> "check my Python version"
        m_sys = re.search(r"(?:naa|na|my|నా)\s+(python\s+version|python|version)\s+(?:check|tanihee|తనిఖీ)?", cl, re.IGNORECASE)
        if m_sys:
            target_sys = m_sys.group(1).strip()
            return f"check my {target_sys}"

        # Handle "naa tests run" / "my tests run" -> "run my tests"
        m_test = re.search(r"(?:naa|na|my|నా)\s+(tests|testlu|టెస్ట్స్)\s+(?:run|execute|రన్)?", cl, re.IGNORECASE)
        if m_test:
            return "run my tests"

        # Apply Tenglish verb patterns
        normalized_clause = cl
        for pat, repl in TENGLISH_VERB_PATTERNS:
            if re.search(pat, normalized_clause, re.IGNORECASE):
                normalized_clause = re.sub(pat, repl, normalized_clause, flags=re.IGNORECASE)

        # Apply Tenglish particles
        for pat, repl in TENGLISH_PARTICLES:
            normalized_clause = re.sub(pat, repl, normalized_clause, flags=re.IGNORECASE)

        # Handle "latest commit tell me" / "latest commit cheppu" -> "tell me the latest commit"
        if re.search(r"(?:latest\s+commit|commit)\s+(?:tell\s+me|cheppu)", normalized_clause, re.IGNORECASE):
            return "tell me the latest commit"

        # Re-order "target action" to "action target" if needed (e.g. "calculator open" -> "open calculator")
        words = normalized_clause.split()
        if len(words) >= 2:
            verbs = {"open", "close", "search", "create", "run", "check", "delete", "show", "inspect", "click", "find", "tell me", "tell"}
            last_word = words[-1].lower()
            if last_word in verbs and words[0].lower() not in verbs:
                target_part = " ".join(words[:-1])
                normalized_clause = f"{last_word} {target_part}"

        return normalized_clause.strip()

    def normalize(self, text: str) -> CanonicalTask:
        """Normalize raw input command into canonical English command and structured task metadata."""
        if not text or not isinstance(text, str):
            return CanonicalTask(
                raw_text="",
                canonical_command="",
                detected_language=LanguageType.ENGLISH,
                primary_intent="UNKNOWN",
            )

        raw = text.strip()
        lang = self.detect_language(raw)

        if lang == LanguageType.ENGLISH:
            intent = self._extract_intent(raw)
            return CanonicalTask(
                raw_text=raw,
                canonical_command=raw,
                detected_language=lang,
                primary_intent=intent,
                clauses=[raw],
            )

        # Split multi-step clauses joined by "chesi", "chese", "and then", "then", "and", ","
        raw_trans = self._normalize_telugu_script(raw)
        clause_split_pattern = r"(?i)\s+(?:chesi|chese|and\s+then|then|and|,)\s+"
        raw_clauses = [c.strip() for c in re.split(clause_split_pattern, raw_trans) if c.strip()]

        norm_clauses = [self._normalize_single_clause(c) for c in raw_clauses]
        canonical_cmd = " and ".join(norm_clauses) if len(norm_clauses) > 1 else norm_clauses[0]

        # Cleanup extra whitespace and punctuation
        canonical_cmd = re.sub(r"\s+", " ", canonical_cmd).strip().rstrip(" .?")

        intent = self._extract_intent(canonical_cmd)

        logger.info(
            "MULTILINGUAL_NORMALIZATION input='%s' lang=%s canonical='%s' intent=%s",
            raw,
            lang,
            canonical_cmd,
            intent,
        )

        return CanonicalTask(
            raw_text=raw,
            canonical_command=canonical_cmd,
            detected_language=lang,
            primary_intent=intent,
            clauses=norm_clauses,
        )

    def _extract_intent(self, canonical_cmd: str) -> str:
        """Extract primary intent string from canonical command."""
        lowered = canonical_cmd.lower()
        if lowered.startswith("open") or " open " in lowered:
            return "OPEN"
        if lowered.startswith("search") or " search " in lowered:
            return "SEARCH"
        if lowered.startswith("create") or " create " in lowered:
            return "CREATE"
        if lowered.startswith("run") or " run " in lowered:
            return "RUN"
        if lowered.startswith("check") or " check " in lowered:
            return "CHECK"
        if lowered.startswith("remember") or "remember" in lowered:
            return "REMEMBER"
        if lowered.startswith("inspect") or "inspect" in lowered:
            return "INSPECT"
        if lowered.startswith("click") or "click" in lowered:
            return "CLICK"
        if lowered.startswith("show") or "show" in lowered:
            return "SHOW"
        return "GENERAL"

    def format_response(self, text: str, language: str) -> str:
        """Format voice/text response in natural style matching user language preference."""
        if language == LanguageType.ENGLISH:
            return text

        if language in (LanguageType.TENGLISH, LanguageType.MIXED):
            if "calculator" in text.lower() and "open" in text.lower():
                return "Calculator open chestunnanu."
            if "github" in text.lower() and "open" in text.lower():
                return "GitHub open chestunnanu."
            if "youtube" in text.lower() and "open" in text.lower():
                return "YouTube open chestunnanu."
            if "completed" in text.lower() or "passed" in text.lower():
                return f"{text} Task complete ayindi."
            return text

        if language == LanguageType.TELUGU_SCRIPT:
            if "calculator" in text.lower() and "open" in text.lower():
                return "క్యాలిక్యులేటర్ ఓపెన్ చేస్తున్నాను."
            if "github" in text.lower() and "open" in text.lower():
                return "GitHub ఓపెన్ చేస్తున్నాను."
            if "youtube" in text.lower() and "open" in text.lower():
                return "యూట్యూబ్ ఓపెన్ చేస్తున్నాను."
            if "completed" in text.lower() or "passed" in text.lower():
                return f"{text} పని పూర్తయింది."
            return text

        return text
