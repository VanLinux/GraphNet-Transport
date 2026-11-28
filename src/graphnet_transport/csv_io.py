"""CSV helpers for matrices and tables."""
import csv
import io

def rows_from_text(text, delimiter=None, *, keep_empty=False):
    first = text.splitlines()[0] if text.splitlines() else ""
    delimiter = delimiter or ("\t" if "\t" in first else ";" if ";" in first else ",")
    try:
        return [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)
                if row and (keep_empty or any(cell.strip() for cell in row))]
    except csv.Error as exc:
        raise ValueError(f"CSV inválido. Revisa comillas y separadores. {exc}") from exc


def csv_text(rows):
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue()


def number(value, location="Valor"):
    try:
        return float(value.replace(",", "."))
    except ValueError as exc:
        raise ValueError(f"{location} debe ser numérico. Se encontró «{value}».") from exc
