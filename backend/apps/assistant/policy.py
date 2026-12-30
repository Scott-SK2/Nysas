"""Politique de confirmation (cahier 8.4)."""

from .tools import COLLABORATIVE, IMPACT, READ, RISK_ORDER


def group_risk(risks) -> str:
    """Dans un groupe, le risque le plus élevé s'applique à l'ensemble."""
    return max(risks, key=RISK_ORDER.index)


def effective_level(user_level: int, organization_level: int) -> int:
    """Si les réglages de l'utilisateur et de l'organisation divergent, le plus strict s'applique."""
    return min(user_level, organization_level)


def needs_confirmation(risk, *, level, tools, auto_tools, ambiguous=False, tainted=False) -> bool:
    """| Risque       | Niveau 1     | Niveau 2                                                        |
    | Lecture      | direct       | direct                                                          |
    | Réversible   | confirmation | direct si l'utilisateur l'a activé pour cet outil               |
    | Collaboratif | confirmation | direct si activé, destinataire connu, sans ambiguïté, périmètre |
    | Impact       | confirmation | confirmation                                                    |

    `ambiguous` : une recherche de personne a renvoyé plusieurs résultats pendant ce message.
    `tainted` : le modèle a lu du contenu non fiable (titres, briefs, commentaires) pendant ce message ; une
    écriture qui le suit n'est jamais exécutée sans confirmation, pour qu'une instruction cachée dans ce
    contenu ne puisse rien déclencher seule (8.6).
    """
    if risk == READ:
        return False
    if level < 2 or risk == IMPACT or tainted:
        return True
    if risk == COLLABORATIVE and ambiguous:
        return True
    return not all(tool in auto_tools for tool in tools)
