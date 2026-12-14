"""Operator adapter: the only place contests, wallet, entries and lineups are written."""

from backend.operator.adapter import OperatorAdapter
from backend.operator.mock import MockOperator

__all__ = ["MockOperator", "OperatorAdapter"]
