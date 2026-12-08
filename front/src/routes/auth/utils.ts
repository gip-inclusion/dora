export function getNextPage(url: URL) {
  const next = url.searchParams.get("next");
  const basePath = next && next.startsWith("/") ? next : "/";

  // Préserver les query params dans l'url renvoyé, sauf "next" et "lien"
  // (signalement d'un lien de connexion expiré, propre à la page de connexion)
  const paramsToForward = new URLSearchParams();
  for (const [key, value] of url.searchParams) {
    if (key !== "next" && key !== "lien") {
      paramsToForward.set(key, value);
    }
  }

  if (paramsToForward.size === 0) {
    return basePath;
  }

  const separator = basePath.includes("?") ? "&" : "?";
  return `${basePath}${separator}${paramsToForward.toString()}`;
}
