"""Common checks for sensitive values in notes and Git metadata."""

import re

SECRET = re.compile(
    r"(?i)(?:-----BEGIN [\w ]*PRIVATE KEY|\b(?:sk-[\w-]{14,}|gh[pousr]_[\w-]{16,}|"
    r"github_pat_[\w-]{14,}|AKIA[A-Z\d]{16}|xox[baprs]-[\w-]{8,}|\d{7,}:\w[\w-]{25,})|"
    r"\b(?:password|passwd|secret|пароль|токен|token|api[ _-]?key|authorization|access_token)"
    r"\s*[\"']?\s*[:=]\s*\S|bearer\s+\S+|://[^\s/]+:[^\s/]+@|!\[.*?\]\(https?://|<img\b)"
)
