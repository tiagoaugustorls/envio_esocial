from dataclasses import dataclass
from typing import Callable, Literal, Optional

Severity = Literal["info", "warning", "error"]
InputType = Literal["text", "digits", "cpf", "uf", "date"]

@dataclass
class Issue:
    code: str
    message: str
    xpath: str
    hint: str
    input_type: InputType
    severity: Severity = "error"
    validator: Optional[Callable[[str], bool]] = None
