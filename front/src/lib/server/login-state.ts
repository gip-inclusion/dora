import type { Cookies } from "@sveltejs/kit";

// Valeur aléatoire posée au début de la connexion et transmise au back, qui
// la lie au code de connexion : le callback ne peut échanger ce code que dans
// le navigateur qui a commencé la connexion.
export const LOGIN_STATE_KEY = "login_state";

const COOKIE_OPTIONS = {
  path: "/auth",
  httpOnly: true,
  sameSite: "lax",
  secure: true,
} as const;

export function setLoginState(cookies: Cookies) {
  const state = crypto.randomUUID();
  // Le temps de passer par ProConnect, création de compte et vérification de
  // l’e-mail comprises
  cookies.set(LOGIN_STATE_KEY, state, { ...COOKIE_OPTIONS, maxAge: 60 * 60 });
  return state;
}

export function popLoginState(cookies: Cookies) {
  const state = cookies.get(LOGIN_STATE_KEY);
  cookies.delete(LOGIN_STATE_KEY, COOKIE_OPTIONS);
  return state;
}
