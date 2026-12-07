import { API_URL } from "#lib/env.ts";
import { log, logException } from "#lib/utils/logger.ts";

// La déconnexion ne doit pas rester bloquée si l’API ne répond pas
const REVOKE_TOKEN_TIMEOUT_MS = 5000;

export async function revokeToken(token: string): Promise<void> {
  try {
    const response = await fetch(`${API_URL}/auth/logout/`, {
      method: "POST",
      headers: {
        Authorization: `Token ${token}`,
        Accept: "application/json; version=1.0",
      },
      signal: AbortSignal.timeout(REVOKE_TOKEN_TIMEOUT_MS),
    });
    // 401 : jeton déjà révoqué (déconnexion ou connexion sur un autre appareil)
    if (!response.ok && response.status !== 401) {
      log(`logout error: API returned ${response.status}`);
    }
  } catch (err) {
    logException(err);
  }
}
