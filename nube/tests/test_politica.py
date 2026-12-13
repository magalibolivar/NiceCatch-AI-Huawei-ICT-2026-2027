"""
Pruebas de la política de decisión (nicecatch/policy.py): quién tiene la última palabra.

Lo que confirma el collar no se silencia; la IA suma las caídas que el collar dejó pasar.

Uso: python nube/tests/test_politica.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nicecatch.escalation import kind_for_decision  # noqa: E402
from nicecatch.policy import (ALERT, ALERT_AI, ALERT_COLLAR, ALERT_UNVERIFIED, NO_ALERT, alert_text,  # noqa: E402
                                 alert_trial, decide)

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


CONF, DISC = "fall_confirmed", "false_alarm_not_still"
cases = [
    ("collar confirmó + IA alta -> alerta", 0.9, CONF, ALERT, True),
    ("collar confirmó + IA baja -> alerta igual (no se silencia)", 0.1, CONF, ALERT_COLLAR, True),
    ("collar confirmó + IA no responde -> alerta sin verificar", None, CONF, ALERT_UNVERIFIED, True),
    ("collar descartó + IA alta -> la IA la rescata", 0.8, DISC, ALERT_AI, True),
    ("collar descartó + IA baja -> sin alerta", 0.2, DISC, NO_ALERT, False),
    ("collar descartó + IA no responde -> sin alerta", None, DISC, NO_ALERT, False),
]
for name, p, outcome, action, notify in cases:
    d = decide(p, outcome, 0.5)
    check(name, d.action == action and d.notify == notify, f"({d.action}: {d.reason})")

check("umbral exacto cuenta como caída", decide(0.5, DISC, 0.5).action == ALERT_AI)
check("cada alerta tiene su texto y su tipo de incidente",
      len({alert_text(decide(p, o, 0.5), "c", 1).splitlines()[0] for _, p, o, a, n in cases if n}) == 4
      and {kind_for_decision(a) for a in (ALERT, ALERT_COLLAR, ALERT_AI, ALERT_UNVERIFIED)}
      == {"fall", "fall_collar", "fall_ai", "fall_unverified"})
TRIG = "ai_trigger"
check("segundo disparador: p 0,8 (>= umbral 0,5) no alcanza -> sin alerta", decide(0.8, TRIG, 0.5).action == NO_ALERT)
check("segundo disparador: p 0,9 -> la IA avisa", decide(0.9, TRIG, 0.5).action == ALERT_AI)
check("segundo disparador: sin IA nunca alarma", decide(None, TRIG, 0.5).action == NO_ALERT)
check("segundo disparador: un umbral global más alto que 0,9 se respeta", decide(0.92, TRIG, 0.95).action == NO_ALERT)
check("por toma: collar o IA", alert_trial(True, [0.1], 0.5) and alert_trial(False, [0.2, 0.7], 0.5)
      and not alert_trial(False, [0.2, None, float("nan")], 0.5))

ok = all(results.values())
print(f"\nRESULTADO: {'OK' if ok else 'HAY FALLAS'} ({sum(results.values())}/{len(results)})")
sys.exit(0 if ok else 1)
