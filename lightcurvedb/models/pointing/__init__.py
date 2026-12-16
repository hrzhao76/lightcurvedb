"""Corrections from measured map coordinates to calibrated sky positions."""

from .base import PointingModelProtocol, PointingModelStats
from .const import ConstantPointingModel
from .poly import PolynomialCoefficients, PolynomialPointingModel

PointingModel = ConstantPointingModel | PolynomialPointingModel

__all__ = [
    "ConstantPointingModel",
    "PointingModel",
    "PointingModelProtocol",
    "PointingModelStats",
    "PolynomialCoefficients",
    "PolynomialPointingModel",
]
