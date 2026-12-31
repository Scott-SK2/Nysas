"""Compléments au contrat généré."""


def account_deletion_body(result, generator, request, public):
    """Le générateur ne décrit pas de corps pour DELETE : celui de DELETE /me (mot de passe) est ajouté ici."""
    operation = result["paths"].get("/api/v1/me", {}).get("delete")
    if operation is not None:
        result["components"]["schemas"]["AccountDeletionRequest"] = {
            "type": "object",
            "properties": {"password": {"type": "string", "writeOnly": True}},
            "required": ["password"],
        }
        operation["requestBody"] = {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AccountDeletionRequest"}}},
        }
    return result
