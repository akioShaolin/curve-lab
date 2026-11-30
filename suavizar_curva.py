#!/usr/bin/env python3
"""Regular time grids and centered moving averages for CSV / JSON records."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

MAX_POINTS = 1_000_000
MAX_WINDOW_WORK = 25_000_000
EPOCH = datetime(1970, 1, 1)
EXCEL_EPOCH = datetime(1899, 12, 30)
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:e[+-]?[0-9]+)?", re.I)
FACTORS = {
    **dict.fromkeys(("", "s", "sec", "secs", "second", "seconds"), 1),
    **dict.fromkeys(("m", "min", "mins", "minute", "minutes"), 60),
    **dict.fromkeys(("h", "hr", "hrs", "hour", "hours"), 3600),
    **dict.fromkeys(("d", "day", "days"), 86400),
}


def interval_us(text: str) -> int:
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)\s*([a-z]*)", text.strip().lower())
    if not match or match[2] not in FACTORS:
        raise ValueError("use um intervalo como 60.0s, 5min, 1h ou segundos sem sufixo")
    value = Decimal(match[1].replace(",", ".")) * FACTORS[match[2]] * 1_000_000
    if value <= 0 or value != value.to_integral_value():
        raise ValueError("o intervalo deve ser positivo e múltiplo de 1 microssegundo")
    return int(value)


def parse_number(value, decimal: str = ".") -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("valor numérico inválido")
    if isinstance(value, str):
        text = value.strip()
        if decimal == ",":
            if "." in text:
                raise ValueError("separador decimal incompatível")
            text = text.replace(",", ".")
        if not NUMBER.fullmatch(text):
            raise ValueError("valor numérico inválido")
        value = text
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("valor não finito")
    return number


def fixed_zone(text: str):
    if text.upper() == "Z":
        return timezone.utc
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", text)
    if not m or int(m[2]) > 23 or int(m[3]) > 59:
        raise ValueError("fuso inválido; use Z ou ±HH:MM")
    offset = int(m[2]) * 60 + int(m[3])
    return timezone(timedelta(minutes=offset if m[1] == "+" else -offset))


def parse_date(value, date_format: str = "auto", decimal: str = ".") -> datetime:
    if date_format == "excel":
        if parse_number(value, decimal) is None:
            raise ValueError("serial Excel ausente")
        text = str(value).strip().replace(",", ".")
        serial = Decimal(text)
        if not (Decimal(61) <= serial < Decimal(2_958_466)):
            raise ValueError("serial Excel fora do intervalo da época 1900 (mínimo: 61)")
        us = int((serial * 86_400_000_000).to_integral_value())
        return EXCEL_EPOCH + timedelta(microseconds=us)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("data/hora deve ser texto (ou use --date-format excel)")
    text = value.strip()
    if date_format in ("auto", "iso") and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?)?", text
    ):
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    if date_format in ("auto", "br"):
        m = re.fullmatch(
            r"(\d{2})/(\d{2})/(\d{4})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d{1,6}))?)?(?:\s*(Z|[+-]\d{2}:?\d{2}))?)?", text
        )
        if m:
            zone = m[8]
            if zone and len(zone) == 5:
                zone = zone[:3] + ":" + zone[3:]
            return datetime(int(m[3]), int(m[2]), int(m[1]), int(m[4] or 0), int(m[5] or 0),
                            int(m[6] or 0), int((m[7] or "").ljust(6, "0")), fixed_zone(zone) if zone else None)
    if date_format not in ("auto", "iso", "br", "excel"):
        return datetime.strptime(text, date_format)
    raise ValueError("data/hora inválida")


def to_us(dt: datetime) -> int:
    delta = dt - EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def validated_points(rows, x, y, options):
    points: dict[int, float] = {}
    dropped = duplicates = 0
    awareness = None
    default_zone = fixed_zone(options.timezone) if options.timezone else None
    for index, row in enumerate(rows, 1):
        try:
            if x not in row or y not in row:
                raise ValueError("coluna ausente no registro")
            value = parse_number(row[y], options.input_decimal)
            dt = parse_date(row[x], options.date_format, options.input_decimal)
            if value is None:
                dropped += 1
                continue
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"registro {index}: {exc}") from None
        if dt.tzinfo is None and default_zone is not None:
            dt = dt.replace(tzinfo=default_zone)
        dated = dt.utcoffset() is not None
        if awareness is not None and dated != awareness:
            raise ValueError("mistura de datas com e sem fuso; informe --timezone para as datas sem offset")
        awareness = dated
        if dated:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        tick = to_us(dt)
        if tick in points:
            duplicates += 1
            if options.duplicate_policy == "error":
                raise ValueError(f"registro {index}: instante duplicado")
            if options.duplicate_policy == "first":
                continue
        points[tick] = value
    if len(points) < 2:
        raise ValueError("são necessários ao menos dois instantes válidos e distintos")
    return sorted(points.items()), dropped, duplicates, bool(awareness)


def resample(points, step, interpolate=False, max_gap=None):
    """O(m+n) for sorted distinct points and a regular grid."""
    if step <= 0 or len(points) < 2:
        raise ValueError("intervalo e pontos insuficientes")
    count = (points[-1][0] - points[0][0]) // step + 1
    if count > MAX_POINTS:
        raise ValueError(f"a grade excede {MAX_POINTS:,} pontos; aumente o intervalo")
    j = segment = 0
    sampled = []
    for k in range(count):
        tick = points[0][0] + k * step
        while j + 1 < len(points) and points[j + 1][0] <= tick:
            if max_gap is not None and points[j + 1][0] - points[j][0] > max_gap:
                segment += 1
            j += 1
        a, b = points[j], points[min(j + 1, len(points) - 1)]
        if a[0] == tick or a[0] == b[0]:
            value = a[1]
        elif max_gap is not None and b[0] - a[0] > max_gap:
            value = None
        elif interpolate:
            value = a[1] + ((tick - a[0]) / (b[0] - a[0])) * (b[1] - a[1])
        else:
            value = a[1] if tick - a[0] <= b[0] - tick else b[1]
        if value is not None and not math.isfinite(value):
            raise ValueError("a interpolação excedeu a faixa numérica")
        sampled.append((tick, value, segment))
    return sampled


def moving_average(sampled, window):
    if not isinstance(window, int) or window < 1 or window % 2 != 1:
        raise ValueError("--window deve ser inteiro, positivo e ímpar")
    if len(sampled) * min(window, len(sampled)) > MAX_WINDOW_WORK:
        raise ValueError("janela grande demais para essa grade")
    m = window // 2
    result = []
    for i, (_, value, segment) in enumerate(sampled):
        # Missing spans split segments, including gaps skipped entirely by the grid.
        if value is None:
            result.append(None)
            continue
        neighbors = [v for _, v, s in sampled[max(0, i - m): i + m + 1] if v is not None and s == segment]
        average = sum(neighbors) / len(neighbors) if neighbors else None
        if average is not None and not math.isfinite(average):
            raise ValueError("a média excedeu a faixa numérica")
        result.append(average)
    return result


def read_csv(path: Path, delimiter: str | None):
    with path.open(encoding="utf-8-sig", newline="") as f:
        if delimiter is None:
            try:
                delimiter = csv.Sniffer().sniff(f.read(16_384), delimiters=",;").delimiter
            except csv.Error as exc:
                raise ValueError("não detectei o delimitador; use --input-delimiter") from exc
            f.seek(0)
        reader = csv.DictReader(f, delimiter=delimiter, strict=True)
        fields = reader.fieldnames or []
        if not fields or len(set(fields)) != len(fields) or any(not c.strip() for c in fields):
            raise ValueError("o CSV precisa de um cabeçalho com colunas únicas e não vazias")
        rows = list(reader)
        if any(None in row for row in rows):
            raise ValueError("linha CSV com mais campos do que o cabeçalho")
    return rows, fields, delimiter


def json_rows(value, collection=None):
    if isinstance(value, list) and collection is None:
        rows, key = value, None
    elif isinstance(value, dict):
        candidates = [k for k, v in value.items() if isinstance(v, list)]
        key = collection if collection is not None else candidates[0] if len(candidates) == 1 else None
        if key is None or not isinstance(value.get(key), list):
            raise ValueError("informe --collection com a chave da lista de registros no JSON")
        rows = value[key]
    else:
        raise ValueError("JSON deve ser lista de objetos ou objeto com uma lista")
    if not rows or any(not isinstance(v, dict) for v in rows):
        raise ValueError("a lista precisa conter registros (objetos JSON)")
    return rows, key


def _no_constant(value):
    raise ValueError(f"constante JSON fora do padrão: {value}")


def run(options):
    source, output = options.input, options.output
    ext = source.suffix.lower()
    if ext not in (".csv", ".json") or ext != output.suffix.lower():
        raise ValueError("entrada e saída devem ter a mesma extensão: .csv ou .json")
    if source.resolve() == output.resolve() or (output.exists() and source.samefile(output)):
        raise ValueError("use destinos diferentes para não sobrescrever a entrada")
    if ext == ".json" and (options.excel or options.delimiter or options.input_delimiter or options.decimal):
        raise ValueError("delimitadores e decimal de saída são opções de CSV")
    if options.precision is not None and not 0 <= options.precision <= 15:
        raise ValueError("--precision deve estar entre 0 e 15")
    if options.window < 1 or options.window % 2 != 1:
        raise ValueError("--window deve ser inteiro, positivo e ímpar")
    sep = ","
    if ext == ".csv":
        rows, keys, sep = read_csv(source, options.input_delimiter)
        envelope, key = None, None
    else:
        with source.open(encoding="utf-8-sig") as f:
            envelope = json.load(f, parse_constant=_no_constant)
        rows, key = json_rows(envelope, options.collection)
        keys = list(rows[0])
    if not rows or not keys:
        raise ValueError("arquivo sem registros")
    x, y = options.x_column or keys[0], options.y_column
    if x not in keys or y not in keys or x == y:
        raise ValueError("selecione colunas X e Y existentes e distintas")
    if ext == ".csv":
        if any(row[x] is None or row[y] is None for row in rows):
            raise ValueError("linha CSV termina antes de uma coluna selecionada")
        trailing = sum(any(value is None for value in row.values()) for row in rows)
        if trailing:
            print(f"{trailing} registros sem campos finais não selecionados; X e Y preservados", file=sys.stderr)
    xtra, smooth = f"{y}_original", f"{y}_suavizado"
    if x in (xtra, smooth):
        raise ValueError("o nome da coluna X coincide com uma coluna de saída")
    points, dropped, duplicates, aware = validated_points(rows, x, y, options)
    maxgap = interval_us(options.max_gap) if options.max_gap else None
    sampled = resample(points, interval_us(options.interval), options.interp, maxgap)
    filtered = moving_average(sampled, options.window)
    processed = []
    for (tick, raw, _), avg in zip(sampled, filtered):
        dt = EPOCH + timedelta(microseconds=tick)
        if options.precision is not None:
            raw = None if raw is None else round(raw, options.precision)
            avg = None if avg is None else round(avg, options.precision)
        processed.append({x: dt.isoformat(sep=" ") + ("Z" if aware else ""), xtra: raw, smooth: avg})
    if ext == ".json":
        # Serialize before opening the destination, including the preserved envelope.
        result = processed if key is None else {**envelope, key: processed}
        output.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    else:
        delimiter = options.delimiter or (";" if options.excel else sep)
        decimal = options.decimal or ("," if options.excel else ".")
        with output.open("w", encoding="utf-8-sig" if options.excel else "utf-8", newline="") as f:
            writer = csv.writer(f, delimiter=delimiter)
            writer.writerow([x, xtra, smooth])
            def format_value(value):
                return "" if value is None else str(value).replace(".", decimal)
            writer.writerows([r[x], format_value(r[xtra]), format_value(r[smooth])] for r in processed)
    print(f"{len(rows)} registros · {dropped} sem valor · {duplicates} duplicados ({options.duplicate_policy}) · "
          f"{len(processed)} posições na grade · {'interpolação' if options.interp else 'vizinho mais próximo'}", file=sys.stderr)


def parser():
    p = argparse.ArgumentParser(description="Reamostra séries temporais e aplica média móvel centrada (uso offline).")
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--x-column", help="coluna de tempo (padrão: a primeira)")
    p.add_argument("--y-column", required=True)
    p.add_argument("--interval", required=True, help="60.0s, 5min, 1h ou segundos sem sufixo")
    p.add_argument("--interp", action="store_true", help="interpolação linear em vez do vizinho mais próximo")
    p.add_argument("--window", type=int, default=5, help="janela inteira positiva e ímpar")
    p.add_argument("--date-format", default="auto", help="auto, iso, br, excel (1900) ou formato strptime")
    p.add_argument("--timezone", help="Z ou ±HH:MM para datas sem fuso; datas com fuso saem em UTC")
    p.add_argument("--collection", help="chave da lista de registros em um objeto JSON")
    p.add_argument("--max-gap", help="não preencher nem misturar médias através de lacunas maiores")
    p.add_argument("--duplicate-policy", choices=("last", "first", "error"), default="last")
    p.add_argument("--input-delimiter", choices=(",", ";"))
    p.add_argument("--input-decimal", choices=(".", ","), default=".")
    p.add_argument("--delimiter", choices=(",", ";"), help="delimitador CSV de saída")
    p.add_argument("--decimal", choices=(".", ","), help="separador decimal CSV de saída")
    p.add_argument("--precision", type=int, help="arredonda somente ao escrever o arquivo")
    p.add_argument("--excel", action="store_true", help="CSV com ;, decimal vírgula e BOM UTF-8")
    return p


def main():
    p = parser()
    try:
        run(p.parse_args())
    except (ValueError, OSError, OverflowError, csv.Error) as error:
        p.error(str(error))


if __name__ == "__main__":
    main()
