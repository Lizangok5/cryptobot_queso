"""Construcción de señales de entrada/salida a partir de condiciones de mercado.

Este módulo no vuelve a calcular indicadores ni umbrales: consume las columnas
creadas por :mod:`core.market_analysis`. Así la estrategia de Freqtrade, las
pruebas y cualquier análisis posterior comparten una única definición de señal.
"""

from __future__ import annotations

from typing import Final

import pandas as pd

ENTRY_TAG: Final[str] = "trend_pullback"
EXIT_TAG: Final[str] = "trend_deterioration"


class SignalError(ValueError):
    """No existen las columnas necesarias para construir la señal."""


def build_entry_signal(dataframe: pd.DataFrame) -> pd.Series:
    """Devuelve una serie booleana con la señal de entrada larga.

    La señal ya viene calculada por ``add_market_conditions``; aquí sólo se
    valida y se normaliza a ``bool`` para que Freqtrade escriba 0/1 sin
    ambigüedad.
    """
    if "entry_long" not in dataframe.columns:
        raise SignalError("Falta la columna 'entry_long'. Ejecutá add_market_conditions().")
    signal = dataframe["entry_long"].fillna(False).astype(bool)
    return signal.rename("entry_long")


def build_exit_signal(dataframe: pd.DataFrame) -> pd.Series:
    """Devuelve una serie booleana con la señal de salida por deterioro."""
    if "exit_long" not in dataframe.columns:
        raise SignalError("Falta la columna 'exit_long'. Ejecutá add_market_conditions().")
    signal = dataframe["exit_long"].fillna(False).astype(bool)
    return signal.rename("exit_long")


def build_entry_tags(dataframe: pd.DataFrame) -> pd.Series:
    """Etiqueta las entradas para que Freqtrade las registre en sus reportes."""
    signal = build_entry_signal(dataframe)
    tags = pd.Series("", index=dataframe.index, dtype="object")
    tags.loc[signal] = ENTRY_TAG
    return tags.rename("enter_tag")


def build_exit_tags(dataframe: pd.DataFrame) -> pd.Series:
    """Etiqueta las salidas por deterioro de tendencia."""
    signal = build_exit_signal(dataframe)
    tags = pd.Series("", index=dataframe.index, dtype="object")
    tags.loc[signal] = EXIT_TAG
    return tags.rename("exit_tag")


def last_signal(dataframe: pd.DataFrame) -> dict[str, object]:
    """Estado de la última vela, útil para logs y para el comando de estado."""
    if dataframe.empty:
        raise SignalError("No hay velas para evaluar.")
    row = dataframe.iloc[-1]
    return {
        "date": row.get("date"),
        "entry_long": bool(row.get("entry_long", False)),
        "exit_long": bool(row.get("exit_long", False)),
        "enter_tag": ENTRY_TAG if bool(row.get("entry_long", False)) else "",
        "exit_tag": EXIT_TAG if bool(row.get("exit_long", False)) else "",
    }
