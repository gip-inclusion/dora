import { error, redirect } from "@sveltejs/kit";
import { API_URL } from "#lib/env.ts";
import { setLoginState } from "#lib/server/login-state.ts";
import type { Actions } from "./$types";

export const actions: Actions = {
  // Connexion par lien reçu par e-mail, une fois confirmée par l’utilisateur
  default: async ({ request, cookies }) => {
    const sesame = (await request.formData()).get("sesame");
    if (typeof sesame !== "string" || !sesame) {
      error(400, "Lien de connexion invalide");
    }

    const state = setLoginState(cookies);
    redirect(
      303,
      `${API_URL}/auth/authenticate-with-link/${encodeURIComponent(sesame)}/?state=${encodeURIComponent(state)}`,
      { external: [API_URL] }
    );
  },
};
