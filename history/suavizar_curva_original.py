#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import csv
import json
import math
import os
import re
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Any, Optional


# =========================
# Utilidades básicas
# =========================

def parse_float(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)

    s = str(value).strip()
    if s == "":
        return None

    # tenta decimal com vírgula
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def format_number_for_output(value):
    return "" if value is None else value


def detect_file_type(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        return "csv"
    if ext == ".json":
        return "json"
    raise ValueError("Arquivo de entrada/saída deve ser .csv ou .json")


# =========================
# Intervalo de tempo
# =========================

def parse_interval_to_seconds(text: str) -> float:
    """
    Exemplos aceitos:
    60
    60s
    0.5s
    1min
    5m
    1h
    2d
    """
    s = str(text).strip().lower().replace(" ", "")
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)([a-z]*)", s)
    if not match:
        raise ValueError(f"Intervalo inválido: {text}")

    value = float(match.group(1).replace(",", "."))
    unit = match.group(2)

    if unit in ("", "s", "sec", "secs", "second", "seconds"):
        factor = 1.0
    elif unit in ("m", "min", "mins", "minute", "minutes"):
        factor = 60.0
    elif unit in ("h", "hr", "hrs", "hour", "hours"):
        factor = 3600.0
    elif unit in ("d", "day", "days"):
        factor = 86400.0
    else:
        raise ValueError(f"Unidade de intervalo não suportada: {unit}")

    seconds = value * factor
    if seconds <= 0:
        raise ValueError("--interval deve ser maior que zero.")
    return seconds


# =========================
# Datas
# =========================

EXCEL_EPOCH = datetime(1899, 12, 30)

DATE_FORMATS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y",
]


def excel_serial_to_datetime(serial: float) -> datetime:
    return EXCEL_EPOCH + timedelta(days=serial)


def try_parse_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None

    # já é datetime
    if isinstance(value, datetime):
        return value

    # número -> tenta Excel serial
    if isinstance(value, (int, float)):
        return excel_serial_to_datetime(float(value))

    s = str(value).strip()
    if s == "":
        return None

    # tenta formatos textuais
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass

    # tenta ISO genérico
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        pass

    # tenta serial Excel com vírgula decimal
    num = parse_float(s)
    if num is not None:
        return excel_serial_to_datetime(num)

    return None


def format_datetime_like_input(dt: datetime, sample_value: Any) -> str:
    """
    Tenta preservar o estilo da entrada.
    """
    if sample_value is None:
        return dt.strftime("%Y-%m-%d %H:%M:%S")

    if isinstance(sample_value, (int, float)):
        delta = dt - EXCEL_EPOCH
        return str(delta.days + delta.seconds / 86400 + dt.microsecond / 86400_000000)

    s = str(sample_value).strip()

    if "T" in s:
        if len(s) >= 19:
            return dt.strftime("%Y-%m-%dT%H:%M:%S")
        return dt.strftime("%Y-%m-%dT%H:%M")

    if "/" in s:
        if len(s) >= 19:
            return dt.strftime("%d/%m/%Y %H:%M:%S")
        if len(s) >= 16:
            return dt.strftime("%d/%m/%Y %H:%M")
        return dt.strftime("%d/%m/%Y")

    if "-" in s:
        if len(s) >= 19:
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        if len(s) >= 16:
            return dt.strftime("%Y-%m-%d %H:%M")
        return dt.strftime("%Y-%m-%d")

    return dt.strftime("%Y-%m-%d %H:%M:%S")


# =========================
# CSV / JSON
# =========================

def sniff_csv_delimiter(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        if ";" in sample:
            return ";"
        return ","


def load_csv(path: str) -> Tuple[List[Dict], str]:
    delimiter = sniff_csv_delimiter(path)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        return list(reader), delimiter


def save_csv(path: str, rows: List[Dict], delimiter: str):
    if not rows:
        raise ValueError("Não há dados para salvar em CSV.")

    fieldnames = list(rows[0].keys())
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def load_json(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def extract_rows_from_json(data):
    if isinstance(data, list):
        return data, "list"
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, list) and (len(v) == 0 or isinstance(v[0], dict)):
                return v, ("dict_list", k)
    raise ValueError(
        "JSON não suportado. Use uma lista de objetos ou um objeto contendo uma lista de objetos."
    )


def rebuild_json(original_data, processed_rows, mode):
    if mode == "list":
        return processed_rows
    if isinstance(mode, tuple) and mode[0] == "dict_list":
        key = mode[1]
        new_data = dict(original_data)
        new_data[key] = processed_rows
        return new_data
    return processed_rows


# =========================
# Processamento numérico
# =========================

def linear_interpolate(x: List[float], y: List[float], xi: float):
    if xi < x[0] or xi > x[-1]:
        return None

    if xi == x[0]:
        return y[0]
    if xi == x[-1]:
        return y[-1]

    for i in range(len(x) - 1):
        x0, x1 = x[i], x[i + 1]
        y0, y1 = y[i], y[i + 1]

        if x0 <= xi <= x1:
            if y0 is None or y1 is None:
                return None
            if x1 == x0:
                return y0
            t = (xi - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)

    return None


def nearest_value(x: List[float], y: List[float], xi: float):
    best_idx = None
    best_dist = None

    for i, xv in enumerate(x):
        if y[i] is None:
            continue
        dist = abs(xv - xi)
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best_idx = i

    return y[best_idx] if best_idx is not None else None


def moving_average(values: List[Optional[float]], window: int) -> List[Optional[float]]:
    if window < 1:
        raise ValueError("--window deve ser >= 1")

    radius = window // 2
    result = []

    for i in range(len(values)):
        start = max(0, i - radius)
        end = min(len(values), i + radius + 1)

        valid = [v for v in values[start:end] if v is not None and not math.isnan(v)]
        result.append(sum(valid) / len(valid) if valid else None)

    return result


def build_uniform_time_axis(start_ts: float, end_ts: float, interval_s: float) -> List[float]:
    result = []
    current = start_ts
    eps = interval_s * 1e-9

    while current <= end_ts + eps:
        result.append(round(current, 9))
        current += interval_s

    return result


# =========================
# Núcleo
# =========================

def process_rows_time_based(
    rows: List[Dict],
    x_col: str,
    y_col: str,
    interval_s: float,
    interp: bool,
    window: int,
) -> List[Dict]:
    cleaned: List[Tuple[datetime, float]] = []
    first_valid_x_raw = None

    for row in rows:
        raw_x = row.get(x_col)
        raw_y = row.get(y_col)

        dt = try_parse_datetime(raw_x)
        y = parse_float(raw_y)

        if dt is None or y is None:
            continue

        if first_valid_x_raw is None:
            first_valid_x_raw = raw_x

        cleaned.append((dt, y))

    if len(cleaned) < 2:
        raise ValueError(
            "É necessário pelo menos 2 pontos válidos para processar. "
            "Verifique a coluna de data/hora e a coluna numérica."
        )

    cleaned.sort(key=lambda p: p[0])

    # remove duplicidade de tempo mantendo o último valor
    dedup = {}
    for dt, y in cleaned:
        dedup[dt.timestamp()] = y

    x_vals = sorted(dedup.keys())
    y_vals = [dedup[x] for x in x_vals]

    new_x = build_uniform_time_axis(x_vals[0], x_vals[-1], interval_s)

    new_y = []
    for xi in new_x:
        yi = linear_interpolate(x_vals, y_vals, xi) if interp else nearest_value(x_vals, y_vals, xi)
        new_y.append(yi)

    smooth_y = moving_average(new_y, window)

    out_rows = []
    for xi, yi_raw, yi_smooth in zip(new_x, new_y, smooth_y):
        dt = datetime.fromtimestamp(xi)
        out_rows.append({
            x_col: format_datetime_like_input(dt, first_valid_x_raw),
            f"{y_col}_original": format_number_for_output(yi_raw),
            f"{y_col}_suavizado": format_number_for_output(yi_smooth),
        })

    return out_rows


# =========================
# Main
# =========================

def main():
    parser = argparse.ArgumentParser(
        description="Suaviza uma curva em CSV/JSON usando data/hora como eixo X."
    )
    parser.add_argument("input", help="Arquivo de entrada (.csv ou .json)")
    parser.add_argument("output", help="Arquivo de saída (.csv ou .json)")
    parser.add_argument("--x-column", required=True, help="Nome da coluna de data/hora")
    parser.add_argument("--y-column", required=True, help="Nome da coluna numérica a suavizar")
    parser.add_argument(
        "--interval",
        required=True,
        help="Intervalo entre pontos do novo gráfico. Exemplos: 60s, 5min, 1h"
    )
    parser.add_argument("--interp", action="store_true", help="Interpola os pontos faltantes")
    parser.add_argument("--window", type=int, default=5, help="Janela da média móvel (padrão: 5)")

    args = parser.parse_args()

    in_type = detect_file_type(args.input)
    out_type = detect_file_type(args.output)

    if in_type != out_type:
        raise ValueError("A saída deve ter o mesmo formato da entrada.")

    interval_s = parse_interval_to_seconds(args.interval)

    if in_type == "csv":
        rows, delimiter = load_csv(args.input)
        out_rows = process_rows_time_based(
            rows=rows,
            x_col=args.x_column,
            y_col=args.y_column,
            interval_s=interval_s,
            interp=args.interp,
            window=args.window,
        )
        save_csv(args.output, out_rows, delimiter)

    else:
        original_data = load_json(args.input)
        rows, mode = extract_rows_from_json(original_data)

        out_rows = process_rows_time_based(
            rows=rows,
            x_col=args.x_column,
            y_col=args.y_column,
            interval_s=interval_s,
            interp=args.interp,
            window=args.window,
        )

        rebuilt = rebuild_json(original_data, out_rows, mode)
        save_json(args.output, rebuilt)

    print(f"Arquivo processado com sucesso: {args.output}")


if __name__ == "__main__":
    main()