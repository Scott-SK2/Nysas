from django.dispatch import Signal

# Envoyés dans la transaction de l'écriture. Arguments : `event`, `actor`.
event_important_change = Signal()
event_cancelled = Signal()
