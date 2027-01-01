from openpyxl import load_workbook

from ..config import TENANT_ALIASES, WORKBOOK


REFERENCE_SHEETS = {"Start here", "All fields"}


def row_to_document(headers, row):
    document = {}
    for field, value in zip(headers, row, strict=True):
        *parents, name = field.split(".")
        target = document
        for parent in parents:
            target = target.setdefault(parent, {})
        target[name] = value
    return document


class Workbook:
    def __init__(self, path=WORKBOOK):
        self.path = path

    def load(self, only=None):
        workbook = load_workbook(self.path, read_only=True, data_only=True)
        try:
            collections = {}
            for sheet in workbook:
                if sheet.title in REFERENCE_SHEETS or (only and sheet.title not in only):
                    continue
                rows = iter(sheet.values)
                headers = next(rows)
                documents = []
                for number, row in enumerate(rows, start=2):
                    if all(value is None for value in row):
                        continue
                    document = row_to_document(headers, row)
                    if not document.get("_id") or not document.get("tenantId"):
                        raise ValueError(f"Missing record or tenant ID in {sheet.title}, row {number}.")
                    documents.append(document)
                collections[sheet.title] = documents
            return collections
        finally:
            workbook.close()

    def tenants(self):
        users = self.load({"users"})["users"]
        tenant_ids = sorted({row["tenantId"] for row in users})
        return dict(zip(TENANT_ALIASES, tenant_ids, strict=True))
