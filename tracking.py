from datetime import date, datetime
import hashlib
from io import BytesIO
import json
from zipfile import BadZipFile, ZipFile


from domain import ai_match_score, match_breakdown, LEVELS, RULES, default_state
from integrations import safe_url, valid_email


CONTACT_FIELDS = [
    ("event", "Evento"), ("date", "Fecha"), ("name", "Nombre"), ("company", "Empresa / cargo"),
    ("spark", "Tema en común"), ("email", "Correo"), ("follow_up", "Seguimiento"),
    ("linkedin", "Agregado en LinkedIn"), ("twitter", "Twitter / X"), ("notes", "Notas"),
]
APPLICATION_FIELDS = [
    ("company", "Empresa"), ("added", "Fecha de registro"), ("url", "Enlace"),
    ("role", "Cargo"), ("kind", "Tipo de puesto"), ("source", "Fuente"),
    ("contact", "Contacto"), ("contact_role", "Cargo / empresa del contacto"), ("email", "Correo"),
    ("status", "Estado"), ("sent", "Fecha de postulación"), ("coffee", "Charla informal"),
    ("thanks", "Agradecimiento"), ("coffee_date", "Fecha de charla"), ("interview", "Fecha de entrevista"),
    ("follow_up", "Seguimiento"), ("notes", "Comentarios / notas"),
]
OFFER_FIELDS = ("title", "company", "url", "apply_url", "source", "sources", "location", "mode", "eligibility",
                "date", "onsite_days", "seniority", "inferred", "reason", "status", "salary", "salary_type",
                "salary_value", "currency", "salary_source", "requirements", "tags", "tag_reason", "kind", "description",
                "demo", "rubros", "interest", "note", "draft")
EXTRA_OFFER_FIELDS = ("tip", "deadline", "deadline_time", "contact_email", "mail_subject", "ai_score", "ai_reason", "ai_criteria", "discovery_score")
PROFILE_FIELDS = tuple(default_state()["profile"])
SHEETS = {
    "Perfil": ("profile", [(k, k) for k in PROFILE_FIELDS]),
    "Rubros": ("rubros", [("name", "Nombre"), ("terms", "Cargos y términos"), ("levels", "Reglas de seniority")]),
    "Ofertas": ("jobs", [(k, k) for k in OFFER_FIELDS + EXTRA_OFFER_FIELDS]),
    "Networking": ("contacts", CONTACT_FIELDS),
    "Postulaciones": ("applications", [*APPLICATION_FIELDS, ("offer_id", "ID de oferta")]),
    "Historial": ("runs", [(k, k) for k in ("at", "model", "version", "filters", "prompt", "queries", "sources", "results", "suggestions", "source_report", "query_limited", "discovered", "analyzed", "filtered")]),
    "Preferencias": ("preferences", [("settings", "Configuración")]),
}
JSON_PREFIX = "piques-json:"
TEXT_PREFIX = "piques-text:"
LARGE_PREFIX = "piques-long:"
LEGACY_PREFIXES = ("rumbo-json:", "rumbo-text:", "rumbo-long:")


def write_excel(state):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    workbook = Workbook()
    start = workbook.active
    start.title = "Piques"
    start.append(["Piques / 1"])
    start.append(["Respaldo editable de Piques. Conservá la fila de encabezados y los ID de registros existentes."])
    start.append(["Las celdas con piques-json contienen datos compuestos. Textos largos conserva su contenido íntegro."])
    large = workbook.create_sheet("Textos largos")
    large.append(["Referencia", "Parte", "Contenido"])

    def encoded(value):
        if isinstance(value, (dict, tuple, list, bool)):
            value = JSON_PREFIX + json.dumps(value, ensure_ascii=False)
        elif isinstance(value, str) and value.startswith((JSON_PREFIX, TEXT_PREFIX, LARGE_PREFIX, *LEGACY_PREFIXES)):
            value = TEXT_PREFIX + value
        if isinstance(value, str) and len(value) > 28000:
            key = str(large.max_row)
            for index, start in enumerate(range(0, len(value), 28000)):
                large.append([key, index, value[start:start + 28000]])
                large.cell(large.max_row, 3).data_type = "s"
            return LARGE_PREFIX + key
        return value

    for title, (key, fields) in SHEETS.items():
        sheet = workbook.create_sheet(title)
        sheet.append(["ID", *(header for _, header in fields)])
        records = state[key]
        if key == "profile":
            records = {"perfil": records}
        elif key == "preferences":
            records = {"configuración": {"settings": records}}
        elif key == "runs":
            records = {record["id"]: record for record in records}
        for identifier, record in records.items():
            sheet.append([identifier, *(encoded(record.get(column)) for column, _ in fields)])
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        for col in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(col)].width = 24 if col > 1 else 30

    workbook.move_sheet(large, offset=len(workbook.sheetnames) - 2)
    start.column_dimensions["A"].width = 104
    for sheet in workbook:
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="1B4965")
            cell.font = Font(name="Calibri", color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center")
        sheet.row_dimensions[1].height = 21
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def string(value):
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    return str(value or "").strip()


def read_excel(source):
    from openpyxl import load_workbook
    try:
        with ZipFile(source) as archive:
            if sum(item.file_size for item in archive.infolist()) > 60 * 1024 * 1024:
                raise ValueError("El contenido descomprimido es demasiado grande.")
        source.seek(0)
        workbook = load_workbook(source, read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, OSError, KeyError) as error:
        raise ValueError("El archivo no es un Excel válido.") from error
    try:
        if any(name in workbook and workbook[name]["A1"].value == f"{name} / 1" for name in ("Piques", "Rumbo")):
            return import_backup(workbook)
        return import_networking(workbook)
    finally:
        workbook.close()


def import_backup(workbook):
    chunks = {}
    if "Textos largos" in workbook:
        for ref, part, value in workbook["Textos largos"].iter_rows(min_row=2, max_col=3, values_only=True):
            if ref is not None:
                chunks.setdefault(str(ref), {})[int(part)] = str(value or "")

    def decode(value):
        if isinstance(value, (date, datetime)):
            return string(value)
        if not isinstance(value, str):
            return value
        for prefix in (LARGE_PREFIX, LEGACY_PREFIXES[2]):
            if value.startswith(prefix):
                group = chunks[value[len(prefix):]]
                value = "".join(group[i] for i in range(len(group)))
                break
        for prefix in (JSON_PREFIX, LEGACY_PREFIXES[0]):
            if value.startswith(prefix):
                return json.loads(value[len(prefix):])
        for prefix in (TEXT_PREFIX, LEGACY_PREFIXES[1]):
            if value.startswith(prefix):
                return value[len(prefix):]
        return value

    result = {}
    for title, (key, fields) in SHEETS.items():
        if title not in workbook:
            continue
        rows = iter(workbook[title].iter_rows(max_col=len(fields) + 1, values_only=True))
        header = list(next(rows, ()))
        optional = EXTRA_OFFER_FIELDS if key == "jobs" else ("seniority", "work_mode", "date_from", "date_to", "priority", "search_rubros") if key == "profile" else ("source_report", "query_limited", "discovered", "analyzed", "filtered") if key == "runs" else ()
        if "ID" not in header or any(label not in header for field, label in fields if field not in optional):
            raise ValueError(f"Faltan encabezados en {title}.")
        positions = [(field, header.index(label)) for field, label in fields if label in header]
        records = {}
        for row in rows:
            if not any(value is not None for value in row):
                continue
            identifier = string(row[header.index("ID")])
            if not identifier and key in {"contacts", "applications"}:
                identifier = hashlib.sha256(repr(row).encode()).hexdigest()[:24]
            if not identifier:
                raise ValueError(f"Hay una fila sin ID en {title}.")
            record = {field: decode(row[index]) for field, index in positions}
            records[identifier] = record
        if key == "profile":
            result[key] = {k: string(v) for k, v in records.get("perfil", {}).items()}
        elif key == "preferences":
            result[key] = records.get("configuración", {}).get("settings") or {}
            if not isinstance(result[key], dict):
                raise ValueError("La hoja Preferencias no tiene una configuración válida.")
        elif key == "runs":
            result[key] = [{"id": identifier, **record} for identifier, record in records.items()]
            if any(not isinstance(run["filters"], dict) or not isinstance(run["results"], list) for run in result[key]):
                raise ValueError("El historial contiene datos compuestos inválidos.")
        elif key == "jobs":
            for identifier, record in records.items():
                record["id"] = identifier
                for field in ("requirements", "tags", "sources", "rubros"):
                    if not isinstance(record[field], list):
                        raise ValueError(f"El campo {field} de Ofertas debe ser una lista.")
                if any(not isinstance(req, dict) or not isinstance(req.get("text"), str) or not isinstance(req.get("type"), str)
                       for req in record["requirements"]):
                    raise ValueError("Hay requisitos de ofertas con formato inválido.")
                if any(not isinstance(item, str) for field in ("tags", "sources", "rubros") for item in record[field]):
                    raise ValueError("Las etiquetas, rubros y fuentes deben ser texto.")
                for field in ("url", "apply_url", "salary_source"):
                    record[field] = safe_url(record[field])
                record["sources"] = [link for item in record["sources"] if (link := safe_url(item))]
                record["draft"] = record["draft"] if isinstance(record["draft"], dict) else {}
                for field in ("title", "company", "location", "date", "mode", "seniority", "interest", "currency", *EXTRA_OFFER_FIELDS):
                    if field not in {"ai_score", "ai_criteria", "discovery_score"}:
                        record[field] = string(record.get(field))
                local_score = record.get("discovery_score")
                record["discovery_score"] = local_score if type(local_score) is int and 0 <= local_score <= 100 else None
                record["ai_criteria"] = match_breakdown(record.get("ai_criteria"))
                score = record.get("ai_score")
                record["ai_score"] = (ai_match_score(record["ai_criteria"]) if record["ai_criteria"]
                                      else score if type(score) is int and 0 <= score <= 100 else None)
                record["contact_email"] = valid_email(record["contact_email"])
                if type(record["salary_value"]) not in {int, float}:
                    record["salary_value"] = None
            result[key] = records
        elif key == "rubros":
            for record in records.values():
                if not isinstance(record["levels"], dict):
                    raise ValueError("El seniority de Rubros debe conservar su estructura.")
                record["levels"] = {level: value if (value := record["levels"].get(level)) in RULES else "Incluir" for level in LEVELS}
                record["name"], record["terms"] = string(record["name"]), string(record["terms"])
            result[key] = records
        else:
            result[key] = {identifier: {k: string(v) for k, v in record.items()} for identifier, record in records.items()}
    return result


def import_networking(workbook):
    result = {}
    for sheet_name, key, fields, match in [
        ("Networking", "contacts", CONTACT_FIELDS[:-1], ["Event Name", "Date", "Name", "Company / Position"]),
        ("HITLIST", "applications", APPLICATION_FIELDS, ["Company Name", "Date added to spreadsheet", "URL", "Role / Position (URL)"]),
    ]:
        if sheet_name not in workbook:
            continue
        sheet = workbook[sheet_name]
        sheet.reset_dimensions()
        rows = iter(sheet.iter_rows(min_row=2, max_col=len(fields), values_only=True))
        header = next(rows, ())
        if [string(item) for item in header[:4]] != match:
            continue
        records = {}
        for row in rows:
            values = [string(value) for value in row]
            if not any(values):
                continue
            record = {field: value for (field, _), value in zip(fields, values)}
            if key == "applications":
                status = record["status"]
                if status.lower() in {"yes", "y", "sí", "si", "true", "1"}:
                    record["status"] = "Postulada"
                elif status.lower() in {"no", "n", "false", "0"} or not status:
                    record["status"] = "Por postular"
            basis = [record.get(field, "") for field in (("event", "date", "name", "email") if key == "contacts" else ("company", "role", "url", "added"))]
            identifier = hashlib.sha256(json.dumps(basis if any(basis) else values, ensure_ascii=False).encode()).hexdigest()[:24]
            records[identifier] = record
        result[key] = records
    if not result:
        raise ValueError("Usá un respaldo de Piques o la plantilla con las pestañas Networking y HITLIST.")
    return result

