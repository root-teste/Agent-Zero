"""Verificações puras de datas ISO com offset explícito. Sem execução de código."""
from datetime import datetime, timedelta, timezone
import re

STAMP = re.compile(r'\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})\b')
DELTA = re.compile(r'(-?\d+(?:[.,]\d+)?)\s*(horas?|hours?|minutos?|minutes?|dias?|days?)\b', re.I)


def inspect_request(text):
    if re.search(r'\b(?:não|nao|not|never)\s+(?:\w+\s+){0,2}(?:some|somar|adicione|adicionar|add|subtract|subtraia|subtrair|converta|converter|convert)\b', text, re.I):
        return None
    stamps = STAMP.findall(text)
    if len(stamps) != 1:
        return None
    try:
        value = datetime.fromisoformat(stamps[0].replace('Z', '+00:00'))
        deltas = DELTA.findall(text)
        operation = None
        if len(deltas) == 1 and re.search(r'\b(some|somar|adicione|adicionar|add|subtract|subtraia|subtrair)\b', text, re.I):
            amount, unit = deltas[0]
            amount = float(amount.replace(',', '.'))
            if abs(amount) > 1_000_000:
                return None
            if re.search(r'\b(subtract|subtraia|subtrair)\b', text, re.I):
                amount = -amount
            factor = 3600 if unit.lower().startswith(('hora','hour')) else 60 if unit.lower().startswith(('minuto','minute')) else 86400
            value += timedelta(seconds=amount * factor)
            operation = 'datetime.offset_arithmetic'
        elif not deltas and re.search(r'\b(converta|converter|convert)\b', text, re.I) and re.search(r'\bUTC\b', text, re.I):
            operation = 'datetime.to_utc'
        if operation:
            return {'operation':operation, 'result':value.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z'),
                    'assumption':'offset explícito; não calcula regras de timezone/DST de localidades'}
    except (ValueError, OverflowError):
        pass
    return None
