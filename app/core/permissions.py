"""Permission catalogue and default role mapping (seeded into the database).

Authorization is always checked against permission codes loaded from the database
per request — role names are never hardcoded in business logic.
"""

PERMISSIONS: dict[str, str] = {
    "dashboard.read": "View administration dashboard",
    "literature.read": "Read unpublished literature in admin",
    "literature.create": "Create literary works, sections and units",
    "literature.update": "Update literary works, sections and units",
    "literature.delete": "Delete (archive) literary works, sections and units",
    "literature.publish": "Publish and archive literature",
    "taxonomy.manage": "Manage categories, periods, genres and collections",
    "author.manage": "Create and update authors",
    "text.create": "Create text editions",
    "text.update": "Update text edition metadata",
    "translation.create": "Create translations",
    "translation.update": "Update translations",
    "translation.approve": "Approve translations",
    "explanation.create": "Create explanations",
    "explanation.update": "Update explanations",
    "commentary.create": "Create commentaries",
    "commentary.update": "Update commentaries",
    "commentary.approve": "Approve commentaries",
    "glossary.manage": "Manage glossary entries",
    "source.create": "Create source editions and citations",
    "source.update": "Update source editions and citations",
    "content.review": "View review queue and review content",
    "content.approve": "Approve content",
    "content.reject": "Reject content",
    "content.import": "Import content",
    "content.export": "Export content",
    "daily_poem.manage": "Schedule daily poems",
    "user.read": "View users",
    "user.manage": "Manage users and assign non-privileged roles",
    "role.read": "View roles and permissions",
    "role.manage": "Manage roles and permissions",
    "audit.read": "View audit logs",
    "settings.manage": "Manage system settings",
}

ALL = list(PERMISSIONS)
_CONTENT_EDIT = [
    "literature.read", "literature.create", "literature.update", "author.manage",
    "text.create", "text.update", "translation.create", "translation.update",
    "explanation.create", "explanation.update", "commentary.create", "commentary.update",
    "glossary.manage", "source.create", "source.update",
]

ROLES: dict[str, dict] = {
    "super_admin": {"name": "Super Admin", "description": "Full control, including roles", "permissions": ALL},
    "administrator": {
        "name": "Administrator", "description": "Everything except role management",
        "permissions": [p for p in ALL if p != "role.manage"],
    },
    "content_manager": {
        "name": "Content Manager", "description": "Manages content and its publication",
        "permissions": _CONTENT_EDIT + [
            "dashboard.read", "literature.delete", "literature.publish", "taxonomy.manage",
            "translation.approve", "commentary.approve",
            "content.review", "content.approve", "content.reject", "content.import", "content.export",
            "daily_poem.manage",
        ],
    },
    "editor": {"name": "Editor", "description": "Creates and edits content", "permissions": _CONTENT_EDIT + ["dashboard.read"]},
    "reviewer": {
        "name": "Reviewer", "description": "Reviews and approves content",
        "permissions": ["literature.read", "dashboard.read", "content.review", "content.approve", "content.reject",
                        "translation.approve", "commentary.approve"],
    },
    "contributor": {
        "name": "Contributor", "description": "Submits draft content",
        "permissions": ["literature.read", "literature.create", "translation.create", "explanation.create",
                        "commentary.create", "text.create", "source.create"],
    },
    "reader": {"name": "Reader", "description": "Public reader with a personal account (no admin access)", "permissions": []},
}
DEFAULT_REGISTRATION_ROLE = "reader"
# Roles that an actor without `role.manage` may never assign.
PRIVILEGED_ROLES = {"super_admin", "administrator"}
