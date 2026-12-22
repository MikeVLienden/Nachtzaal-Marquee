"""Dutch source messages shared by the Qt Quick and Python UI."""

from functools import lru_cache
from pathlib import Path
import re

_CONTEXT = 'Nachtzaal'
_ARGUMENT = re.compile(r'%([1-9][0-9]*)')


def _substitute(template, values):
    # Interpolate once, even when a value itself contains placeholder text.
    def replace(match):
        i = int(match[1]) - 1
        return str(values[i]) if i < len(values) else match[0]

    return _ARGUMENT.sub(replace, template)


class UserMessage(ValueError):
    """Known, UI-safe application failure, translated only when displayed."""

    def __init__(self, source, *values):
        self.source = source
        self.values = values
        super().__init__(_substitute(source, values))


@lru_cache(maxsize=1)
def _english():
    # Keep Qt out of HTTP/utility modules until a localized message is shown.
    from PySide6.QtCore import QTranslator

    translator = QTranslator()
    directory = Path(__file__).parent / 'qml' / 'i18n'
    return translator if translator.load(str(directory / 'qml_en.qm')) else None


def message(language, source, *values):
    if language == 'en' and source:
        translator = _english()
        if translator is not None:
            source = translator.translate(_CONTEXT, source) or source
    return _substitute(source, values)


def error_message(language, error, fallback):
    if isinstance(error, UserMessage):
        return message(language, error.source, *error.values)
    return message(language, fallback)
