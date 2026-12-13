"""
Selección de umbrales sin fuga de datos, por toma (lo que importa en la práctica: si una
caída da alguna alerta y si una actividad cotidiana da alguna falsa alarma).

Las reglas se fijaron ANTES de mirar los resultados de la validación anidada:

  umbral de alerta (t_alerta): en la grilla 0,30-0,90 (paso 0,05), el que maximiza el F1 por
      toma de la política del sistema (collar O IA >= t). Empate -> el más alto.
  umbral urgente (t_urgente): el menor t en [t_alerta, 0,99] (paso 0,01) tal que, entre las
      tomas que avisa SOLO la IA (el collar no confirmó) con p >= t, la precisión sea >= 95 %
      con al menos MIN_SOPORTE avisos. Si ninguno cumple, 0,99.

En la validación anidada, cada persona que se evalúa queda afuera también de la elección de
umbrales: se eligen con probabilidades fuera de muestra de las OTRAS personas (validación
interna por grupos) y recién después se aplican a la persona excluida.
"""

from __future__ import annotations

import numpy as np

ALERT_GRID = np.round(np.arange(0.30, 0.9001, 0.05), 2)
URGENT_PRECISION = 0.95
MIN_SOPORTE = 10


def trial_max_prob(prob, t_of, n_trials) -> np.ndarray:
    """Probabilidad máxima de la IA en cada toma (0 si la toma no tuvo ninguna ventana)."""
    out = np.zeros(n_trials)
    p = np.nan_to_num(np.asarray(prob, float), nan=0.0)
    np.maximum.at(out, np.asarray(t_of, int), p)
    return out


def _counts(y, pred):
    y, pred = np.asarray(y, int), np.asarray(pred, int)
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    tn = int(((pred == 0) & (y == 0)).sum())
    rec = tp / (tp + fn) if tp + fn else 0.0
    prec = tp / (tp + fp) if tp + fp else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "recall": round(rec, 4), "precision": round(prec, 4),
            "f1": round(f1, 4)}


def policy(pmax, collar, t_alerta) -> np.ndarray:
    return np.maximum(np.asarray(collar, int), (np.asarray(pmax) >= t_alerta).astype(int))


def choose_alert(pmax, y, collar) -> float:
    best, best_t = -1.0, float(ALERT_GRID[0])
    for t in ALERT_GRID:
        f1 = _counts(y, policy(pmax, collar, t))["f1"]
        if f1 >= best:  # empate -> el más alto (la grilla va creciendo)
            best, best_t = f1, float(t)
    return best_t


def choose_urgent(pmax, y, collar, t_alerta) -> float:
    ai_only = np.asarray(collar, int) == 0
    for t in np.round(np.arange(t_alerta, 0.9901, 0.01), 2):
        sel = ai_only & (np.asarray(pmax) >= t)
        n = int(sel.sum())
        if n >= MIN_SOPORTE and np.asarray(y)[sel].mean() >= URGENT_PRECISION:
            return float(t)
    return 0.99


def evaluate(pmax, y, collar, t_alerta, t_urgente) -> dict:
    """Métricas por toma de la política y cómo se reparten los avisos por nivel."""
    pmax, y, collar = np.asarray(pmax), np.asarray(y, int), np.asarray(collar, int)
    pred = policy(pmax, collar, t_alerta)
    ai_only = (collar == 0) & (pmax >= t_alerta)
    urgent = ai_only & (pmax >= t_urgente)
    check = ai_only & (pmax < t_urgente)
    return {**_counts(y, pred), "t_alerta": t_alerta, "t_urgente": t_urgente,
            "solo_ia_urgente": {"caidas": int((urgent & (y == 1)).sum()), "falsas": int((urgent & (y == 0)).sum())},
            "solo_ia_check": {"caidas": int((check & (y == 1)).sum()), "falsas": int((check & (y == 0)).sum())}}


def per_group(pmax, y, collar, groups, thresholds: dict | tuple) -> dict:
    """Métricas por persona. thresholds: (t_alerta, t_urgente) fijos o {grupo: (t_alerta, t_urgente)}."""
    out = {}
    groups = np.asarray(groups)
    for grp in sorted(set(groups.tolist())):
        m = groups == grp
        ta, tu = thresholds[grp] if isinstance(thresholds, dict) else thresholds
        out[grp] = evaluate(np.asarray(pmax)[m], np.asarray(y)[m], np.asarray(collar)[m], ta, tu)
    return out


def pooled(pmax, y, collar, groups, thresholds: dict) -> dict:
    """Junta las tomas de todas las personas, cada una con los umbrales de su pliegue."""
    groups = np.asarray(groups)
    pred = np.zeros(len(y), int)
    urg = np.zeros(len(y), bool)
    chk = np.zeros(len(y), bool)
    for grp, (ta, tu) in thresholds.items():
        m = groups == grp
        pred[m] = policy(np.asarray(pmax)[m], np.asarray(collar)[m], ta)
        ai = m & (np.asarray(collar) == 0) & (np.asarray(pmax) >= ta)
        urg |= ai & (np.asarray(pmax) >= tu)
        chk |= ai & (np.asarray(pmax) < tu)
    y = np.asarray(y, int)
    return {**_counts(y, pred),
            "solo_ia_urgente": {"caidas": int((urg & (y == 1)).sum()), "falsas": int((urg & (y == 0)).sum())},
            "solo_ia_check": {"caidas": int((chk & (y == 1)).sum()), "falsas": int((chk & (y == 0)).sum())}}


def inner_folds(groups, k: int) -> list[list[str]]:
    """Reparte las personas en k grupos fijos (orden alfabético, por turnos): reproducible."""
    names = sorted(set(np.asarray(groups).tolist()))
    return [names[i::k] for i in range(k)]
