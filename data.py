from dataclasses import dataclass
from typing import Dict


@dataclass
class Employee:
    name: str
    role: str
    gender: str
    max_days: int
    availability: Dict[str, str]


@dataclass
class ShiftRequirement:
    servers: int
    runners: int
    hostesses: int


@dataclass
class DayRequirement:
    lunch: ShiftRequirement
    dinner: ShiftRequirement
