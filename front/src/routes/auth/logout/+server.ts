import type { RequestHandler } from "@sveltejs/kit";
import { revokeToken } from "#lib/requests/auth.ts";
import { AUTH_STATE_KEY, TOKEN_KEY } from "#lib/utils/auth.ts";

export const POST: RequestHandler = async ({ cookies }) => {
  const token = cookies.get(TOKEN_KEY);

  if (token) {
    // Révocation du jeton côté API : effacer le cookie ne suffit pas
    await revokeToken(token);
  }

  cookies.delete(TOKEN_KEY, { path: "/" });
  cookies.delete(AUTH_STATE_KEY, { path: "/" });
  return new Response(null, { status: 204 });
};
