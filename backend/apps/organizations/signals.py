from django.dispatch import Signal

# Envoyé dans la transaction de la révocation, avec `membership` et `actor`.
membership_revoked = Signal()
