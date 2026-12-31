"""Assistant IA (cahier, chapitre 8). Le modèle propose, le serveur décide.

Traitement d'un message (8.2) : authentifier, construire le contexte, appeler le modèle, valider, classer le
risque, exécuter ou demander l'approbation, répondre à partir du résultat réel. Aucun appel au fournisseur
n'a lieu dans une transaction de base de données.
"""

import hashlib
import json
import logging
import uuid
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone
from rest_framework import serializers

from apps.agenda import services as agenda
from apps.audit import services as audit
from apps.missions import services as missions
from apps.notifications import services as notifications
from apps.organizations import access
from apps.organizations.models import Contact, Role, Team
from common.errors import (
    ActionExpired,
    ApiError,
    ApprovalStale,
    AssistantUnavailable,
    Forbidden,
    NotFound,
    QuotaExceeded,
    RateLimited,
    ValidationFailed,
)
from common.time import DAYS

from . import llm, policy, prompts
from .models import (
    ActionApproval,
    ActionRequest,
    AssistantProfile,
    AssistantQuota,
    AssistantUsage,
    AutonomyRule,
    Conversation,
    Message,
)
from .tools import ASK_USER, IMPACT, TOOLS, AskUserArgs, Context, default_day_before_time, tool_schemas

logger = logging.getLogger(__name__)
S = ActionRequest.State
MAX_TURNS = 8
HISTORY_LIMIT = 40
# Outils dont le résultat contient du texte libre écrit par d'autres (titres, briefs, lieux).
TAINTING_TOOLS = {"get_agenda", "get_missions", "get_mission_status"}

# --- Accès, débit, quotas ------------------------------------------------------------------------------------


def _membership(actor, organization_id):
    """Organisation active et droit d'utiliser l'assistant (par défaut : dirigeants et administrateurs)."""
    membership = access.membership_for(actor, organization_id)
    if membership.role not in settings.NYSAS["ASSISTANT_ROLES"]:
        raise Forbidden("L'assistant n'est pas ouvert à votre rôle.")
    return membership


def _check_rate(actor):
    limit = settings.NYSAS["ASSISTANT_MESSAGES_PER_MINUTE"]
    now = timezone.now()
    key = f"assistant-rate:{actor.pk}:{int(now.timestamp() // 60)}"
    cache.add(key, 0, 120)
    if cache.incr(key) > limit:
        raise RateLimited(headers={"Retry-After": str(60 - now.second)})


def _month():
    return timezone.now().date().replace(day=1)


def _check_quota(tenant):
    quota = AssistantQuota.objects.filter(tenant=tenant).values_list("monthly_requests", flat=True).first()
    limit = quota if quota is not None else settings.NYSAS["ASSISTANT_MONTHLY_REQUESTS_PER_TENANT"]
    used = AssistantUsage.objects.filter(tenant=tenant, month=_month()).aggregate(n=Sum("requests"))["n"] or 0
    if used >= limit:
        raise QuotaExceeded(headers={"Retry-After": "86400"})
    if used + 1 >= limit * settings.NYSAS["ASSISTANT_QUOTA_ALERT_RATIO"]:
        notifications.notify(
            tenant.owner, "assistant.quota_alert", dedup_key=f"assistant-quota:{tenant.pk}:{_month()}",
            payload={"used": used + 1, "limit": limit},
        )  # fmt: skip
        logger.warning("assistant quota above alert ratio", extra={"tenant_id": str(tenant.pk)})


def _record_usage(actor, tenant, *, requests=0, input_tokens=0, output_tokens=0, audio_seconds=0):
    cost = (
        Decimal(input_tokens) * Decimal(str(settings.LLM_INPUT_PRICE))
        + Decimal(output_tokens) * Decimal(str(settings.LLM_OUTPUT_PRICE))
    ) / Decimal(1_000_000) + Decimal(audio_seconds) * Decimal(str(settings.STT_PRICE_PER_MINUTE)) / Decimal(60)
    AssistantUsage.objects.get_or_create(user=actor, tenant=tenant, month=_month())
    AssistantUsage.objects.filter(user=actor, tenant=tenant, month=_month()).update(
        requests=F("requests") + requests,
        input_tokens=F("input_tokens") + input_tokens,
        output_tokens=F("output_tokens") + output_tokens,
        audio_seconds=F("audio_seconds") + audio_seconds,
        estimated_cost=F("estimated_cost") + cost,
    )


# --- Dictée (8.7) --------------------------------------------------------------------------------------------

AUDIO_TYPES = {
    "audio/mp4": "isobmff", "audio/m4a": "isobmff", "audio/x-m4a": "isobmff", "audio/webm": "matroska",
    "video/webm": "matroska",
}  # fmt: skip


def transcribe(actor, organization_id, audio: bytes, mime: str, *, transcriber=None) -> dict:
    """Transcrit une dictée courte. Le texte revient à l'utilisateur, qui le corrige avant de l'envoyer : rien
    n'est transmis à l'assistant ici. L'audio n'est conservé nulle part."""
    from apps.files import sniff

    from . import stt

    membership = _membership(actor, organization_id)
    _check_rate(actor)
    limit = settings.NYSAS["DICTATION_MAX_SECONDS"]
    family = AUDIO_TYPES.get(mime.split(";")[0].strip().lower())
    if family is None or sniff.detect(audio[:4096]) != family:
        raise ValidationFailed(fields={"audio": ["Formats acceptés : m4a et webm."]})
    too_long = ValidationFailed(fields={"audio": [f"{limit} secondes au plus."]})
    if len(audio) > settings.NYSAS["DICTATION_MAX_BYTES"] or (stt.m4a_duration(audio) or 0) > limit:
        raise too_long
    try:
        text, seconds = (transcriber or stt.get_transcriber()).transcribe(
            audio, mime, get_profile(actor).language, llm.TIMEOUT_SECONDS
        )
    except stt.TranscriptionError:
        raise AssistantUnavailable("La dictée est indisponible. Saisissez votre demande au clavier.")
    finally:
        del audio
    _record_usage(actor, membership.organization.tenant, audio_seconds=round(seconds))
    audit.record(
        actor, "assistant.transcription", via="assistant", organization_id=membership.organization_id,
        object_type="user", object_id=actor.pk, changes={"seconds": round(seconds)},
    )  # fmt: skip
    if seconds > limit:
        raise too_long
    return {"text": text.strip()[:2000], "duration_seconds": round(seconds, 1)}


# --- Profil --------------------------------------------------------------------------------------------------


def get_profile(actor):
    profile, _ = AssistantProfile.objects.get_or_create(user=actor)
    return profile


@transaction.atomic
def update_profile(actor, data: dict):
    profile = get_profile(actor)
    for name in ("display_name", "language", "autonomy_level"):
        if name in data:
            setattr(profile, name, data[name])
    profile.save()
    for rule in data.get("rules", []):
        tool = TOOLS.get(rule["tool"])
        if tool is None or tool.is_read:
            raise ValidationFailed(fields={"rules": [f"Outil inconnu : {rule['tool']}."]})
        if tool.risk == IMPACT and rule["auto_execute"]:
            raise ValidationFailed(fields={"rules": [f"{tool.name} demande toujours une confirmation."]})
        _membership(actor, rule["organization_id"])
        AutonomyRule.objects.update_or_create(
            user=actor, organization_id=rule["organization_id"], tool=tool.name,
            defaults={"auto_execute": rule["auto_execute"]},
        )  # fmt: skip
    audit.record(actor, "assistant.profile_update", profile, changes={"autonomy_level": profile.autonomy_level})
    return profile


# --- Conversations -------------------------------------------------------------------------------------------


def list_conversations(actor):
    return Conversation.objects.filter(user=actor, organization_id__in=access.organization_ids(actor))


def get_conversation(actor, conversation_id):
    conversation = list_conversations(actor).filter(pk=conversation_id).first()
    if conversation is None:
        raise NotFound()
    return conversation


def delete_conversation(actor, conversation_id):
    get_conversation(actor, conversation_id).delete()


# --- Contexte et appel du modèle -----------------------------------------------------------------------------


def _context(actor, membership):
    """Date et fuseau, organisation, équipes et contacts visibles, objets récents utiles. Rien d'autre."""
    organization_id = membership.organization_id
    teams = Team.objects.filter(organization_id=organization_id)
    contacts = Contact.objects.none()
    if membership.role == Role.EXTERNAL:
        teams = teams.filter(pk__in=access.team_ids(membership))
    else:
        contacts = Contact.objects.filter(organization_id=organization_id).order_by("name")[:30]
    now = timezone.now()
    upcoming = agenda.list_events(actor, organization_id=organization_id, start=now).order_by("start_at")[:5]
    recent = missions.list_missions(actor, {"organization": organization_id}).order_by("-updated_at")[:5]
    return {
        # Les noms sont des données comme les autres : ils restent dans le bloc délimité.
        "utilisateur": actor.full_name[:80],
        "organisation": membership.organization.name[:80],
        "equipes": [
            {"team_id": str(t.pk), "nom": t.name[:80], "partenaire": t.is_partner} for t in teams.order_by("name")[:30]
        ],
        "contacts": [{"contact_id": str(c.pk), "nom": c.name[:80]} for c in contacts],
        "prochains_evenements": [
            {"event_id": str(e.pk), "titre": e.title[:80], "debut": e.start_at.isoformat(), "version": e.version}
            for e in upcoming
        ],
        "missions_recentes": [
            {"mission_id": str(m.pk), "titre": m.title[:80], "etat": m.state, "version": m.version} for m in recent
        ],
    }


def _system_prompt(actor, membership, profile):
    local = timezone.now().astimezone(ZoneInfo(actor.timezone))
    return prompts.SYSTEM.format(
        name=profile.display_name.replace("<", "").replace(">", ""),
        day_before=default_day_before_time().strftime("%H:%M"),
        now=local.isoformat(timespec="minutes"),
        weekday=DAYS[local.weekday()],
        timezone=actor.timezone,
        context=prompts.wrap(_context(actor, membership)),
    )


def _history(conversation):
    rows = list(conversation.messages.order_by("-created_at", "-id")[:HISTORY_LIMIT])[::-1]
    while rows and rows[0].role != Message.Role.USER:
        rows.pop(0)  # un historique tronqué commence toujours par un message de l'utilisateur
    return [{"role": row.role, **row.content} for row in rows]


def _complete(provider, usage, **kwargs):
    """Délai de 30 secondes par appel, une nouvelle tentative, puis 503 ASSISTANT_UNAVAILABLE (8.8)."""
    for attempt in (1, 2):
        try:
            result = provider.complete(timeout=llm.TIMEOUT_SECONDS, **kwargs)
        except llm.LLMError:
            if attempt == 2:
                raise AssistantUnavailable()
            continue
        usage["input_tokens"] += result.input_tokens
        usage["output_tokens"] += result.output_tokens
        return result


# --- Exécution d'un groupe d'actions -------------------------------------------------------------------------


def _error_info(exc) -> dict:
    if isinstance(exc, serializers.ValidationError):
        detail = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        return {"code": "VALIDATION_ERROR", "message": "Entrée invalide.", "fields": json.loads(json.dumps(detail))}
    return {"code": exc.code, "message": exc.message, "fields": json.loads(json.dumps(exc.fields, default=str))}


def _run_group(ctx, items):
    """Exécute les actions dans l'ordre, dans la transaction appelante. Lève à la première erreur."""
    outcomes = []
    for ref, tool_name, arguments in items:
        tool = TOOLS[tool_name]
        args = tool.args(data=arguments)
        try:
            args.is_valid(raise_exception=True)
            obj, summary = tool.run(ctx, args.validated_data)
        except (ApiError, serializers.ValidationError) as exc:
            exc.failed_ref = ref
            raise
        ctx.refs[ref] = obj
        outcomes.append({"result": {"type": obj._meta.db_table, "id": str(obj.pk)}, "summary": summary})
    return outcomes


def _dry_run(actor, membership, items):
    """Répétition générale : tout est exécuté puis annulé. Les mêmes services valident ainsi les droits, les
    identifiants et les dates que ceux qui exécuteront réellement, et calculent conflits et avertissements."""
    ctx = Context(actor=actor, membership=membership)
    try:
        with transaction.atomic():
            outcomes = _run_group(ctx, items)
            transaction.set_rollback(True)
    except (ApiError, serializers.ValidationError) as exc:
        return None, ctx, {**_error_info(exc), "ref": exc.failed_ref}
    return outcomes, ctx, None


def _args_hash(items) -> str:
    canonical = json.dumps([[tool, arguments] for _, tool, arguments in items], sort_keys=True, ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def _items(actions):
    return [(a.ref, a.tool, a.arguments) for a in actions]


def _execute(actor, actions):
    """Exécute un groupe approuvé : tout réussit ou rien n'est créé. Les droits et les versions sont vérifiés
    à nouveau ici, pas seulement à la proposition (8.5). Appelé dans une transaction qui verrouille le groupe."""
    ActionRequest.objects.filter(pk__in=[a.pk for a in actions]).update(state=S.EXECUTING)
    error = None
    try:
        membership = _membership(actor, actions[0].organization_id)
        ctx = Context(actor=actor, membership=membership)
        with transaction.atomic():
            outcomes = _run_group(ctx, _items(actions))
    except (ApiError, serializers.ValidationError) as exc:
        error = {**_error_info(exc), "ref": getattr(exc, "failed_ref", None)}
    for index, action in enumerate(actions):
        if error:
            action.state, action.error = S.FAILED, error
        else:
            action.state, action.result = S.SUCCEEDED, outcomes[index]["result"]
        action.save(update_fields=["state", "result", "error", "updated_at"])
    audit.record(
        actor, "assistant.execute", actions[0].conversation, via="assistant",
        organization_id=actions[0].organization_id,
        changes={"group_id": str(actions[0].group_id), "tools": [a.tool for a in actions],
                 "state": actions[0].state},
    )  # fmt: skip
    return error


# --- Réponses ------------------------------------------------------------------------------------------------


def _action_data(action):
    return {
        "id": str(action.pk), "ref": action.ref, "tool": action.tool, "arguments": action.arguments,
        "summary": action.summary, "risk": action.risk, "state": action.state, "result": action.result,
        "error": action.error,
    }  # fmt: skip


def _response(conversation, profile, status, text, *, actions=(), missing=(), warnings=(), conflicts=()):
    group = None
    if actions:
        group = {
            "id": str(actions[0].group_id), "args_hash": actions[0].args_hash, "expires_at": actions[0].expires_at,
        }  # fmt: skip
    return {
        "conversation_id": str(conversation.pk),
        "status": status,
        "text": text,
        "missing": list(missing),
        "group": group,
        "actions": [_action_data(a) for a in actions],
        "warnings": list(dict.fromkeys(warnings)),
        "conflicts": list(conflicts),
        # L'assistant est signalé comme une IA dès le premier échange (chapitre 10).
        "assistant": {"name": profile.display_name, "is_ai": True},
    }


def _done_text(actions):
    return "C'est fait. " + " ".join(a.summary for a in actions)


def _failure_text(error):
    return f"Je n'ai rien créé : {error['message']}"


# --- Traitement d'un message ---------------------------------------------------------------------------------


def handle_message(actor, organization_id, conversation_id, text, *, provider=None):
    membership = _membership(actor, organization_id)
    tenant = membership.organization.tenant
    _check_rate(actor)
    _check_quota(tenant)
    profile = get_profile(actor)
    if conversation_id:
        conversation = get_conversation(actor, conversation_id)
        if conversation.organization_id != membership.organization_id:
            raise NotFound()
    else:
        conversation = Conversation(user=actor, organization=membership.organization, title=text[:120])

    provider = provider or llm.get_provider()
    system = _system_prompt(actor, membership, profile)
    schemas = tool_schemas()
    history = _history(conversation) if conversation_id else []
    new_messages = [{"role": "user", "text": text}]
    usage = {"input_tokens": 0, "output_tokens": 0}
    read_calls, ambiguous, tainted = 0, False, False
    outcome = None

    try:
        for _ in range(MAX_TURNS):
            result = _complete(provider, usage, system=system, messages=history + new_messages, tools=schemas)
            calls = result.tool_calls
            if not calls:
                outcome = {"status": "answered", "text": result.text}
                new_messages.append({"role": "assistant", "text": result.text})
                break
            new_messages.append(
                {
                    "role": "assistant",
                    "text": result.text,
                    "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in calls],
                }
            )

            def reply(call, content, is_error=False):
                new_messages.append(
                    {"role": "tool", "tool_call_id": call.id, "name": call.name, "content": content,  # noqa: B023
                     "is_error": is_error}
                )  # fmt: skip

            ask = next((c for c in calls if c.name == ASK_USER), None)
            writes = [c for c in calls if c.name in TOOLS and not TOOLS[c.name].is_read]
            if ask is not None:
                question = AskUserArgs(data=ask.arguments)
                if question.is_valid():
                    for c in calls:
                        reply(c, "Question posée à l'utilisateur." if c is ask else "Ignoré : une question est posée.")
                    outcome = {
                        "status": "needs_input",
                        "text": question.validated_data["question"],
                        "missing": question.validated_data.get("missing", []),
                    }
                    new_messages.append({"role": "assistant", "text": outcome["text"]})
                    break
                for c in calls:
                    reply(c, "ask_user : arguments invalides.", is_error=True)
                continue

            if writes:
                items = [(f"act{i}", c.name, c.arguments) for i, c in enumerate(writes, 1)]
                outcomes, ctx, error = _dry_run(actor, membership, items)
                if error:
                    # Donnée absente, invalide ou hors périmètre : le modèle reformule ou pose une question.
                    for c in calls:
                        reply(c, prompts.wrap({"erreur": error}) if c in writes else "Ignoré.", is_error=True)
                    continue
                outcome = _settle(actor, membership, profile, conversation, items, outcomes, ctx, ambiguous, tainted)
                for c in calls:
                    reply(c, outcome["tool_note"] if c in writes else "Ignoré : une écriture est proposée.")
                new_messages.append({"role": "assistant", "text": outcome["text"]})
                break

            for c in calls:  # appels de lecture
                if read_calls >= settings.NYSAS["ASSISTANT_MAX_READ_CALLS"]:
                    outcome = {
                        "status": "needs_input",
                        "text": "Je n'arrive pas à trouver ce qu'il faut. Pouvez-vous préciser votre demande ?",
                    }
                    break
                read_calls += 1
                tool = TOOLS.get(c.name)
                if tool is None:
                    reply(c, f"Outil inconnu : {c.name}.", is_error=True)
                    continue
                args = tool.args(data=c.arguments)
                try:
                    args.is_valid(raise_exception=True)
                    data = tool.run(Context(actor=actor, membership=membership), args.validated_data)
                except (ApiError, serializers.ValidationError) as exc:
                    reply(c, prompts.wrap({"erreur": _error_info(exc)}), is_error=True)
                    continue
                if c.name == "find_people" and (len(data["members"]) > 1 or len(data["teams"]) > 1):
                    ambiguous = True
                tainted = tainted or c.name in TAINTING_TOOLS
                reply(c, prompts.wrap(data))
            if outcome:
                # L'historique doit rester bien formé : chaque appel d'outil reçoit une réponse.
                answered = {m.get("tool_call_id") for m in new_messages if m["role"] == "tool"}
                for c in calls:
                    if c.id not in answered:
                        reply(c, "Non exécuté : limite d'appels de lecture atteinte.", is_error=True)
                new_messages.append({"role": "assistant", "text": outcome["text"]})
                break
        else:
            outcome = {
                "status": "needs_input",
                "text": "Je n'ai pas réussi à traiter cette demande. Pouvez-vous la reformuler ?",
            }
            new_messages.append({"role": "assistant", "text": outcome["text"]})
    finally:
        _record_usage(actor, tenant, requests=1, **usage)

    actions = outcome.get("actions", [])
    with transaction.atomic():
        if conversation._state.adding:
            conversation.save()
        else:
            Conversation.objects.filter(pk=conversation.pk).update(updated_at=timezone.now())
        linked = [a.result for a in actions if a.result]
        Message.objects.bulk_create(
            [
                Message(
                    conversation=conversation,
                    role=m["role"],
                    content={k: v for k, v in m.items() if k != "role"},
                    linked_objects=linked if m is new_messages[-1] else [],
                )
                for m in new_messages
            ]
        )
        for action in actions:
            action.conversation = conversation
        if actions and actions[0]._state.adding:
            # Une nouvelle proposition remplace les précédentes de la conversation : leur approbation est périmée.
            ActionRequest.objects.filter(conversation=conversation, state=S.PROPOSED).update(
                state=S.REJECTED, error={"code": "SUPERSEDED"}
            )
            ActionRequest.objects.bulk_create(actions)
        audit.record(
            actor, "assistant.message", conversation, via="assistant", organization_id=membership.organization_id,
            changes={"status": outcome["status"], "tools": [a.tool for a in actions]},
        )  # fmt: skip
    return _response(
        conversation, profile, outcome["status"], outcome["text"], actions=actions,
        missing=outcome.get("missing", ()), warnings=outcome.get("warnings", ()),
        conflicts=outcome.get("conflicts", ()),
    )  # fmt: skip


def _settle(actor, membership, profile, conversation, items, outcomes, ctx, ambiguous, tainted):
    """Classe le risque et applique la politique 8.4 : exécution directe ou demande d'approbation."""
    risks = [TOOLS[tool].risk_for(arguments) for _, tool, arguments in items]
    risk = policy.group_risk(risks)
    level = policy.effective_level(profile.autonomy_level, membership.organization.assistant_max_autonomy_level)
    auto_tools = set(
        AutonomyRule.objects.filter(
            user=actor, organization_id=membership.organization_id, auto_execute=True
        ).values_list("tool", flat=True)
    )
    confirm = policy.needs_confirmation(
        risk, level=level, tools=[t for _, t, _ in items], auto_tools=auto_tools, ambiguous=ambiguous, tainted=tainted
    )
    group_id, args_hash = uuid.uuid4(), _args_hash(items)
    expires_at = timezone.now() + timedelta(minutes=settings.NYSAS["ASSISTANT_ACTION_VALIDITY_MINUTES"])
    actions = [
        ActionRequest(
            user=actor, organization=membership.organization, conversation=conversation, group_id=group_id,
            position=index, ref=ref, tool=tool, arguments=arguments, summary=outcomes[index]["summary"][:500],
            args_hash=args_hash, risk=risks[index], expires_at=expires_at,
        )
        for index, (ref, tool, arguments) in enumerate(items)
    ]  # fmt: skip
    base = {"actions": actions, "warnings": ctx.warnings, "conflicts": ctx.conflicts}
    if confirm:
        return {
            **base,
            "status": "awaiting_approval",
            "text": "Voici ce que je vais faire. Vous confirmez ?",
            "tool_note": "Proposé à l'utilisateur, en attente de sa confirmation.",
        }
    # Exécution directe (niveau 2) : le groupe est enregistré puis exécuté dans une seule transaction.
    with transaction.atomic():
        if conversation._state.adding:
            conversation.save()
        ActionRequest.objects.bulk_create(actions)
        error = _execute(actor, actions)
    if error:
        return {**base, "status": "failed", "text": _failure_text(error), "tool_note": "Échec, rien n'a été créé."}
    return {**base, "status": "executed", "text": _done_text(actions), "tool_note": "Exécuté."}


# --- Approbation (8.5) ---------------------------------------------------------------------------------------


def _own_action(actor, action_id):
    """Seul l'utilisateur à l'origine de la demande peut la suivre et l'approuver."""
    action = (
        ActionRequest.objects.filter(pk=action_id, user=actor, organization_id__in=access.organization_ids(actor))
        .select_related("conversation")
        .first()
    )
    if action is None:
        raise NotFound()
    return action


def get_action(actor, action_id):
    action = _own_action(actor, action_id)
    actions = list(ActionRequest.objects.filter(group_id=action.group_id))
    status = {
        S.PROPOSED: "awaiting_approval", S.APPROVED: "awaiting_approval", S.EXECUTING: "executing",
        S.SUCCEEDED: "executed", S.FAILED: "failed", S.REJECTED: "rejected", S.EXPIRED: "expired",
    }[actions[0].state]  # fmt: skip
    text = ""
    if actions[0].state == S.SUCCEEDED:
        text = _done_text(actions)
    elif actions[0].state == S.FAILED:
        text = _failure_text(actions[0].error)
    return _response(action.conversation, get_profile(actor), status, text, actions=actions)


def decide(actor, action_id, decision: str, args_hash: str):
    """La décision vaut pour tout le groupe de l'action. Approuver deux fois n'exécute qu'une fois."""
    action = _own_action(actor, action_id)
    expired = False
    with transaction.atomic():
        actions = list(ActionRequest.objects.select_for_update().filter(group_id=action.group_id))
        state = actions[0].state
        if actions[0].args_hash != args_hash:
            raise ApprovalStale()
        if state == S.EXPIRED or (state == S.PROPOSED and actions[0].expires_at <= timezone.now()):
            ActionRequest.objects.filter(group_id=action.group_id, state=S.PROPOSED).update(state=S.EXPIRED)
            expired = True
        elif decision == "approve":
            if state == S.REJECTED:
                raise ApprovalStale()  # remplacée par une nouvelle proposition, ou déjà refusée
            if state == S.PROPOSED:
                ActionApproval.objects.create(
                    action_request=actions[0], user=actor, decision="approve", args_hash=args_hash
                )
                error = _execute(actor, actions)
                _append_note(action.conversation, _failure_text(error) if error else _done_text(actions), actions)
        elif state == S.PROPOSED:
            ActionApproval.objects.create(action_request=actions[0], user=actor, decision="reject", args_hash=args_hash)
            ActionRequest.objects.filter(group_id=action.group_id).update(state=S.REJECTED, updated_at=timezone.now())
            _append_note(action.conversation, "Annulé par l'utilisateur : rien n'a été créé.", [])
            audit.record(
                actor, "assistant.reject", action.conversation, via="assistant",
                organization_id=action.organization_id, changes={"group_id": str(action.group_id)},
            )  # fmt: skip
        elif state != S.REJECTED:
            raise ValidationFailed("Cette proposition a déjà été exécutée.")
    if expired:
        raise ActionExpired()
    return get_action(actor, action_id)


def _append_note(conversation, text, actions):
    Message.objects.create(
        conversation=conversation, role=Message.Role.ASSISTANT, content={"text": text},
        linked_objects=[a.result for a in actions if a.result],
    )  # fmt: skip


def expire_actions() -> int:
    """Périme les propositions restées sans décision après 15 minutes."""
    return ActionRequest.objects.filter(state=S.PROPOSED, expires_at__lte=timezone.now()).update(
        state=S.EXPIRED, updated_at=timezone.now()
    )
