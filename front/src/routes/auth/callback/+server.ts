import { redirect } from "@sveltejs/kit";
import type { RequestHandler } from "@sveltejs/kit";
import { API_URL, CANONICAL_URL } from "#lib/env.ts";
import { setClientIpHeaders } from "#lib/server/client-ip.ts";
import { popLoginState } from "#lib/server/login-state.ts";
import { TOKEN_KEY, AUTH_STATE_KEY } from "#lib/utils/auth.ts";
import { log, logException } from "#lib/utils/logger.ts";
import { getNextPage } from "../utils";

export const GET: RequestHandler = async ({
  url,
  cookies,
  getClientAddress,
}) => {
  const code = url.searchParams.get("code");
  const state = popLoginState(cookies);

  if (!code) {
    return new Response("Erreur d'authentification : paramètre code manquant", {
      status: 400,
    });
  }

  // Sans le cookie posé au début de la connexion, le code n'a pas été demandé
  // par ce navigateur
  if (!state) {
    return new Response(
      "Erreur d’authentification : la connexion n’a pas été commencée dans ce navigateur",
      { status: 400 }
    );
  }

  const tokenExchangeUrl = `${API_URL}/auth/token-exchange/`;
  const headers = new Headers({
    "Content-Type": "application/json",
    Accept: "application/json; version=1.0",
  });
  // Sans l'IP du visiteur, le back décompte l'appel sur le quota anonyme de
  // l'adresse du front, commun à tous les visiteurs
  setClientIpHeaders(headers, getClientAddress());
  let response: Response;
  try {
    response = await fetch(tokenExchangeUrl, {
      method: "POST",
      headers,
      body: JSON.stringify({ code, state }),
    });
  } catch (err) {
    logException(err);
    return new Response(
      "Erreur d'authentification : service d'échange de token indisponible",
      {
        status: 502,
      }
    );
  }

  if (!response.ok) {
    const body = await response.text();
    log(`callback error: token-exchange returned ${response.status}`, { body });
    return new Response(
      "Erreur d'authentification : l'échange de token a échoué",
      {
        status: 502,
      }
    );
  }

  const data = await response.json();
  const token: string = data.token;
  const expiresIn: number = data.expiresIn;

  cookies.set(TOKEN_KEY, token, {
    path: "/",
    httpOnly: true,
    sameSite: "lax",
    secure: true,
    maxAge: expiresIn,
  });

  cookies.set(AUTH_STATE_KEY, "1", {
    path: "/",
    httpOnly: false,
    sameSite: "lax",
    secure: true,
    maxAge: expiresIn,
  });

  url.searchParams.delete("code");
  const next = getNextPage(url);
  return redirect(302, CANONICAL_URL + next, { external: [CANONICAL_URL] });
};
