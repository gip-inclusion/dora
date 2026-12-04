import { redirect } from "@sveltejs/kit";
import type { RequestHandler } from "@sveltejs/kit";
import { API_URL } from "#lib/env.ts";
import { setLoginState } from "#lib/server/login-state.ts";

// Début de la connexion ProConnect : `next` et `login_hint` sont transmis à
// l'API avec le `state` lié au navigateur
export const GET: RequestHandler = ({ url, cookies }) => {
  const params = new URLSearchParams(url.search);
  params.set("state", setLoginState(cookies));
  redirect(302, `${API_URL}/oidc/login/?${params}`, { external: [API_URL] });
};
