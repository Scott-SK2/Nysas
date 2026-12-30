"""Gabarits des e-mails transactionnels. Textes en français ; à déplacer dans les fichiers de traduction
quand une seconde langue sera ajoutée."""

TEMPLATES = {
    "invitation": (
        "Invitation à rejoindre {organization} sur NYSAS",
        "Bonjour,\n\n{inviter} vous invite à rejoindre « {organization} » sur NYSAS.\n\n"
        "Pour accepter, ouvrez ce lien (valable {days} jours) :\n{url}\n\n"
        "Si vous n'attendiez pas cette invitation, ignorez ce message.",
    ),
    "password_reset": (
        "Réinitialisation de votre mot de passe NYSAS",
        "Bonjour,\n\nPour choisir un nouveau mot de passe, ouvrez ce lien :\n{url}\n\n"
        "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.",
    ),
}


def render(template: str, context: dict) -> tuple[str, str]:
    subject, body = TEMPLATES[template]
    return subject.format(**context), body.format(**context)
