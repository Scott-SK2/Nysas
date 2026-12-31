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
    # Même règle que pour le push : pas de titre de mission, de nom de client ni de lieu dans le message.
    "notification": (
        "NYSAS : {text}",
        "Bonjour,\n\n{text}\n\nPour voir le détail, connectez-vous :\n{url}\n\n"
        "Vous recevez ce message parce que vous avez activé les e-mails dans vos préférences NYSAS.",
    ),
    "export_ready": (
        "Votre export NYSAS est prêt",
        "Bonjour,\n\nL'export de vos données est prêt. Ce lien est valable {days} jours :\n{url}\n\n"
        "Ne le transmettez à personne : il donne accès à vos données.",
    ),
    "account_closed": (
        "Votre compte NYSAS est clôturé",
        "Bonjour,\n\nVotre compte est clôturé. Vos données personnelles seront effacées dans {days} jours.\n\n"
        "D'ici là, vous pouvez télécharger un export de vos données par ce lien :\n{url}\n\n"
        "Si vous n'êtes pas à l'origine de cette demande, répondez à ce message sans attendre.",
    ),
}


def render(template: str, context: dict) -> tuple[str, str]:
    subject, body = TEMPLATES[template]
    return subject.format(**context), body.format(**context)
