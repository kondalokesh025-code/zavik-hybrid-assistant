from .models import User


DEPARTMENT_GROUPS = {
    ("HR", "Human Resources"): {"hr"},
    ("ACCOUNTS", "Accounts"): {"accounting"},
    ("MANAGER", "Sales"): {"sales"},
    ("PROJECT_MANAGER", "Projects"): {"projects"},
    ("SECURITY", "Security"): {"security"},
    ("EMPLOYEE", "Marketing"): {"marketing"},
    ("EMPLOYEE", "Stores"): {"warehouse"},
}
ALL_GROUPS = frozenset({
    "common", "hr", "accounting", "sales", "projects",
    "security", "it", "warehouse", "marketing",
})


class PermissionService:
    def __init__(self, database):
        self.database = database

    def load(self, tenant_id, employee_id):
        # Demo identity selector only; replace with the verified app session.
        row = self.database["users"].find_one(
            {"tenantId": tenant_id, "employeeId": employee_id, "status": "ACTIVE"},
            {"_id": 1, "tenantId": 1, "employeeId": 1, "name": 1,
             "role": 1, "department": 1},
        )
        if not row:
            raise PermissionError("No active employee in this company.")
        groups = {"common"} | DEPARTMENT_GROUPS.get((row["role"], row["department"]), set())
        if (row["role"], row["department"]) == ("ADMIN", "Management"):
            groups = ALL_GROUPS
        return User(row["_id"], row["tenantId"], row["employeeId"], row["name"],
                    row["role"], row["department"], frozenset(groups))

    def refresh(self, user):
        # Reload on every request, so a changed role or inactive account is used.
        current = self.load(user.tenant_id, user.employee_id)
        if current.id != user.id:
            raise PermissionError("Employee identity changed.")
        return current

    @staticmethod
    def require(user, group):
        if group not in user.groups:
            raise PermissionError(f"Your role cannot access {group} records.")

    @staticmethod
    def tenant_filter(user):
        if not user.tenant_id or not user.id:
            raise PermissionError("Missing authenticated identity.")
        return {"tenantId": user.tenant_id}
