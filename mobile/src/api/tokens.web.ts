/**
 * Variante navigateur, pour le développement et les tests de bout en bout uniquement : le stockage sécurisé
 * n'existe pas dans un navigateur. L'application distribuée est native ; le site web a sa propre session par
 * cookies httpOnly.
 */
const KEY = "nysas.refresh";

export const tokenStore = {
  read: async () => window.sessionStorage.getItem(KEY),
  write: async (value: string) => window.sessionStorage.setItem(KEY, value),
  clear: async () => window.sessionStorage.removeItem(KEY),
};
