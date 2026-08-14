from __future__ import annotations

import re
from dataclasses import dataclass

from jarvis.domain.models import PermissionLevel


@dataclass
class ParsedCommand:
    raw: str
    statements: list[str]


class CommandValidator:
    """Normalizes and classifies terminal and PowerShell commands into 5 security tiers."""

    READ_ONLY_PATTERNS: tuple[str, ...] = (
        r"^(python|python3)(\.exe)?\s+--version$",
        r"^(node|node\.exe)\s+--version$",
        r"^(npm|npm\.cmd)\s+--version$",
        r"^(git|git\.exe)\s+--version$",
        r"^(java|java\.exe)\s+-version$",
        r"^(docker|docker\.exe)\s+--version$",
        r"^(git|git\.exe)\s+status(\s+.*)?$",
        r"^(git|git\.exe)\s+branch(\s+.*)?$",
        r"^(git|git\.exe)\s+log(\s+.*)?$",
        r"^get-childitem(\s+.*)?$",
        r"^get-process(\s+.*)?$",
        r"^where(\.exe)?\s+(python|node|npm|git|java|docker)$",
        r"^ls(\s+.*)?$",
        r"^pwd$",
        r"^whoami$",
        r"^echo\s+.*$",
        r"^type\s+.*$",
    )

    SAFE_PATTERNS: tuple[str, ...] = (
        r"^dir(\s+.*)?$",
        r"^pytest(\s+.*)?$",
        r"^(python|python3)(\.exe)?\s+-m\s+pytest(\s+.*)?$",
        r"^(python|python3)(\.exe)?\s+[\w\.-/\\:]+(\.py)?(\s+.*)?$",
        r"^(npm|npm\.cmd)\s+test(\s+.*)?$",
        r"^(npm|npm\.cmd)\s+run\s+test(\s+.*)?$",
        r"^(npm|npm\.cmd)\s+run\s+lint(\s+.*)?$",
        r"^(npm|npm\.cmd)\s+run\s+build(\s+.*)?$",
        r"^(git|git\.exe)\s+diff(\s+.*)?$",
    )


    CONFIRM_PATTERNS: tuple[str, ...] = (
        r"^(npm|npm\.cmd)\s+install(\s+.*)?$",
        r"^(npm|npm\.cmd)\s+i(\s+.*)?$",
        r"^(npm|npm\.cmd)\s+uninstall(\s+.*)?$",
        r"^(pip|pip3)(\.exe)?\s+install(\s+.*)?$",
        r"^(pip|pip3)(\.exe)?\s+uninstall(\s+.*)?$",
        r"^(git|git\.exe)\s+checkout(\s+.*)?$",
        r"^(git|git\.exe)\s+commit(\s+.*)?$",
        r"^(git|git\.exe)\s+add(\s+.*)?$",
        r"^(git|git\.exe)\s+pull(\s+.*)?$",
        r"^(git|git\.exe)\s+push(\s+.*)?$",
        r"^(git|git\.exe)\s+reset(\s+.*)?$",
        r"^(npm|npm\.cmd)\s+run\s+(dev|start|serve)(\s+.*)?$",
        r"^(python|python3)(\.exe)?\s+-m\s+http\.server(\s+.*)?$",
    )

    HIGH_RISK_PATTERNS: tuple[str, ...] = (
        r"\bremove-item\b",
        r"\bdel\b",
        r"\brmdir\b",
        r"\brm\b",
        r"\berase\b",
        r"\bformat\b",
        r"\bshutdown\b",
        r"\brestart\b",
        r"\bnet\s+user\b",
        r"\bnet\s+localgroup\b",
        r"\breg\s+add\b",
        r"\breg\s+delete\b",
        r"\bset-itemproperty\b",
        r"\bnew-itemproperty\b",
        r"\bstop-service\b",
        r"\bstart-service\b",
        r"\bnetsh\b",
        r"\bdiskpart\b",
    )

    BLOCKED_PATTERNS: tuple[str, ...] = (
        r"\bset-mppreference\b",
        r"\bdisable-defender\b",
        r"\bbcdedit\b",
        r"\btakeown\b",
        r"\bicacls\b",
        r"\bencodedcommand\b",
        r"\b-e\b\s+[a-za-z0-9+/=]{20,}",
        r"\bpasswords?\b.*\bextract\b",
        r"\bcredentials?\b.*\bdump\b",
        r"\bmimikatz\b",
        r"\bshadowcopy\b",
        r"\bvssadmin\b",
    )

    @classmethod
    def parse_command(cls, command: str) -> ParsedCommand:
        raw = command.strip()
        chain_split = re.split(r"&&|\|\||;", raw)
        statements: list[str] = []
        for s in chain_split:
            pipe_split = s.split("|")
            for p in pipe_split:
                stmt = p.strip()
                if stmt:
                    statements.append(stmt)
        return ParsedCommand(raw=raw, statements=statements or [raw])

    @classmethod
    def classify_statement(cls, stmt: str) -> PermissionLevel:
        norm = stmt.strip().lower()

        # Check BLOCKED first
        for pat in cls.BLOCKED_PATTERNS:
            if re.search(pat, norm):
                return PermissionLevel.BLOCKED

        # Check HIGH_RISK
        for pat in cls.HIGH_RISK_PATTERNS:
            if re.search(pat, norm):
                return PermissionLevel.HIGH_RISK

        # Check READ_ONLY
        for pat in cls.READ_ONLY_PATTERNS:
            if re.match(pat, norm):
                return PermissionLevel.READ_ONLY

        # Check SAFE
        for pat in cls.SAFE_PATTERNS:
            if re.match(pat, norm):
                return PermissionLevel.SAFE

        # Check CONFIRM
        for pat in cls.CONFIRM_PATTERNS:
            if re.match(pat, norm):
                return PermissionLevel.CONFIRMATION_REQUIRED

        return PermissionLevel.CONFIRMATION_REQUIRED

    @classmethod
    def classify(cls, command: str) -> PermissionLevel:
        parsed = cls.parse_command(command)
        levels = [cls.classify_statement(stmt) for stmt in parsed.statements]

        hierarchy = [
            PermissionLevel.BLOCKED,
            PermissionLevel.HIGH_RISK,
            PermissionLevel.CONFIRMATION_REQUIRED,
            PermissionLevel.SAFE,
            PermissionLevel.READ_ONLY,
        ]

        for level in hierarchy:
            if level in levels:
                return level

        return PermissionLevel.CONFIRMATION_REQUIRED
