"""Contenu de l'export (US-17) : les données de la personne, dans un JSON lisible.

N'y figurent que ses propres données et les objets auxquels elle a pris part. Les données des autres personnes
(annuaire, commentaires d'autrui, pièces jointes) n'en font pas partie.
"""

from django.db.models import Q

from apps.agenda.models import Availability, Event, EventParticipant, Reminder
from apps.assistant.models import AssistantProfile, AutonomyRule, Conversation
from apps.audit.models import AuditLog
from apps.files.models import File
from apps.missions.models import Comment, Mission, MissionAssignment
from apps.notifications import services as notifications
from apps.notifications.models import DeviceToken, Notification
from apps.organizations.models import Membership

from .models import ConsentRecord, DataRequest


def _iso(value):
    return value.isoformat() if value else None


def collect(user) -> dict:
    memberships = list(Membership.objects.filter(user=user).select_related("organization"))
    member_ids = [m.pk for m in memberships]
    events = Event.objects.filter(Q(owner=user) | Q(participants__membership_id__in=member_ids)).distinct()
    # Demandes reçues en propre ou par l'une de ses équipes.
    assignments = MissionAssignment.objects.filter(
        Q(membership_id__in=member_ids) | Q(team__members__membership_id__in=member_ids)
    ).distinct()
    missions = Mission.objects.filter(
        Q(requester=user) | Q(lead_membership_id__in=member_ids) | Q(pk__in=assignments.values("mission_id"))
    ).distinct()
    mine = Q(membership_id__in=member_ids) | Q(responded_by_id__in=member_ids)
    profile = AssistantProfile.objects.filter(user=user).first()
    return {
        "format": "nysas-export-1",
        "profil": {
            "id": str(user.pk), "email": user.email, "nom": user.full_name, "langue": user.locale,
            "fuseau": user.timezone, "mfa_active": user.mfa_enabled, "cree_le": _iso(user.created_at),
        },
        "organisations": [
            {"organisation": m.organization.name, "role": m.role, "statut": m.status, "depuis": _iso(m.created_at)}
            for m in memberships
        ],
        "evenements": [
            {
                "titre": e.title, "debut": _iso(e.start_at), "fin": _iso(e.end_at), "lieu": e.location,
                "description": e.description, "statut": e.status, "cree_par_moi": e.owner_id == user.pk,
            }
            for e in events.order_by("start_at")
        ],
        "reponses_aux_invitations": [
            {"evenement": p.event.title, "reponse": p.response}
            for p in EventParticipant.objects.filter(membership_id__in=member_ids).select_related("event")
        ],
        "disponibilites": [
            {"debut": _iso(a.start_at), "fin": _iso(a.end_at), "type": a.kind}
            for a in Availability.objects.filter(membership_id__in=member_ids)
        ],
        "rappels": [
            {"echeance": _iso(r.remind_at), "texte": r.text, "statut": r.status}
            for r in Reminder.objects.filter(user=user).order_by("remind_at")
        ],
        "missions": [
            {
                "titre": m.title, "brief": m.brief, "lieu": m.location, "etat": m.state, "echeance": _iso(m.due_at),
                "demandee_par_moi": m.requester_id == user.pk, "creee_le": _iso(m.created_at),
            }
            for m in missions.order_by("created_at")
        ],
        "reponses_aux_demandes": [
            {"mission": a.mission.title, "reponse": a.response, "repondu_le": _iso(a.responded_at)}
            for a in assignments.filter(mine).select_related("mission")
        ],
        "commentaires": [
            {"mission": c.mission.title, "texte": c.body, "date": _iso(c.created_at)}
            for c in Comment.objects.filter(author=user).select_related("mission").order_by("created_at")
        ],
        "fichiers_deposes": [
            {"nom": f.name, "taille": f.size, "date": _iso(f.created_at)}
            for f in File.objects.filter(uploader=user, uploaded_at__isnull=False).order_by("created_at")
        ],
        "notifications": [
            {"type": n.kind, "date": _iso(n.created_at), "lue_le": _iso(n.read_at)}
            for n in Notification.objects.filter(user=user).order_by("created_at")
        ],
        "preferences_de_notification": {
            k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in notifications.get_preferences(user).items()
        },
        "appareils": [
            {"plateforme": d.platform, "actif": d.active, "vu_le": _iso(d.last_seen_at)}
            for d in DeviceToken.objects.filter(user=user)
        ],
        "assistant": {
            "profil": {
                "nom": profile.display_name, "langue": profile.language,
                "autonomie": profile.autonomy_level,
            } if profile else None,
            "regles": [
                {"outil": r.tool, "execution_automatique": r.auto_execute}
                for r in AutonomyRule.objects.filter(user=user)
            ],
            "conversations": [
                {
                    "titre": c.title, "date": _iso(c.created_at),
                    "messages": [
                        {"role": m.role, "texte": m.content.get("text", ""), "date": _iso(m.created_at)}
                        for m in c.messages.order_by("created_at") if m.role in ("user", "assistant")
                    ],
                }
                for c in Conversation.objects.filter(user=user).order_by("created_at")
            ],
        },
        "consentements": [
            {"objet": c.subject, "accorde_le": _iso(c.granted_at), "retire_le": _iso(c.withdrawn_at)}
            for c in ConsentRecord.objects.filter(user=user)
        ],
        "demandes_rgpd": [
            {"type": r.type, "statut": r.status, "date": _iso(r.created_at), "echeance": _iso(r.due_at)}
            for r in DataRequest.objects.filter(user=user).order_by("created_at")
        ],
        "journal_de_mes_actions": [
            {"action": a.action, "objet": a.object_type, "date": _iso(a.created_at), "via": a.via}
            for a in AuditLog.objects.filter(actor=user).order_by("created_at")
        ],
    }  # fmt: skip
